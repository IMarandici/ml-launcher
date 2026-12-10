"""Экспорт и импорт сборок профилей в .zip и .mrpack (Modrinth)."""

from __future__ import annotations

import re
import shutil
import time
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from .tasks import TaskCancelled
from .util import (
    UnsafeArchiveError,
    new_id,
    now_iso,
    read_json,
    safe_filename,
    write_json,
    zip_tree,
)

PACK_FORMAT = "ml-launcher-pack"
PACK_VERSION = 1
MANIFEST_NAME = "mlauncher/manifest.json"
PACK_FOLDERS = ("mods", "config", "resourcepacks", "shaderpacks")
OPTIONAL_FOLDERS = ("saves",)

# Формат сборок Modrinth (.mrpack): zip с modrinth.index.json и папками overrides.
MRPACK_INDEX = "modrinth.index.json"
MRPACK_OVERRIDES = ("overrides", "client-overrides")
MRPACK_KINDS = {"mods": "mod", "resourcepacks": "resourcepack", "shaderpacks": "shader"}
MRPACK_LOADERS = {
    "fabric-loader": "fabric",
    "forge": "forge",
    "neoforge": "neoforge",
    "quilt-loader": "quilt",
}
# Ссылки Modrinth CDN содержат id проекта и версии — их сохраняем в профиль,
# чтобы потом можно было восстановить файл через API.
MODRINTH_CDN = re.compile(r"^https?://cdn\.modrinth\.com/data/([^/]+)/versions/([^/]+)/")
MODRINTH_API = "https://api.modrinth.com/v2"
MODRINTH_HOSTS = {"modrinth.com", "www.modrinth.com"}


class ArchiveError(RuntimeError):
    pass


class ArchiveService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths

    # --------------------------------------------------------------- export
    def export(
        self,
        profile_id: str,
        *,
        include_saves: bool = False,
        filename: str | None = None,
        task: Any = None,
    ) -> dict:
        profile = self.app.profiles.get(profile_id)
        directory = self.paths.profile_dir(profile_id)

        pack_profile = {
            key: profile.get(key)
            for key in (
                "name", "icon", "mc_version", "loader", "loader_version",
                "memory", "window", "notes",
            )
        }
        folders = list(PACK_FOLDERS) + (list(OPTIONAL_FOLDERS) if include_saves else [])
        # Пути модов хранятся от корня лаунчера. В манифесте оставляем их
        # относительно профиля, чтобы сборка переносилась между папками.
        pack_mods = []
        for item in profile.get("mods") or []:
            if not isinstance(item, dict):
                continue
            entry = dict(item)
            rel = str(entry.get("file") or "").replace("\\", "/")
            if rel.startswith("profiles/"):
                parts = rel.split("/", 2)
                if len(parts) == 3:
                    rel = parts[2]
            entry["file"] = rel
            pack_mods.append(entry)
        manifest = {
            "format": PACK_FORMAT,
            "format_version": PACK_VERSION,
            "created_at": now_iso(),
            "profile": pack_profile,
            "mods": pack_mods,
            "folders": folders,
        }

        if not filename:
            base = safe_filename(profile.get("name") or "profile", "profile")
            stamp = time.strftime("%Y%m%d-%H%M%S")
            filename = f"{base}-{profile.get('mc_version', 'mc')}-{stamp}.zip"
        target = self.paths.export_file(filename)
        if target.exists():
            target = self.paths.export_file(f"{target.stem}-{new_id('')}{target.suffix}")

        temp_manifest = self.paths.temp / f"manifest-{new_id('')}.json"
        write_json(temp_manifest, manifest)
        entries: list[tuple[Path, str]] = [(temp_manifest, MANIFEST_NAME)]
        for folder in folders:
            local = directory / folder
            if local.is_dir():
                entries.append((local, folder))
        options = directory / "options.txt"
        if options.is_file():
            entries.append((options, "options.txt"))

        if task:
            task.progress(5, stage="export.collect", detail=f"{len(entries)} элементов")

        def on_file(name: str, percent: int) -> None:
            if task:
                task.progress(5 + percent * 0.92, stage="export.write", detail=name)

        zip_tree(target, directory, entries, on_file=on_file)
        temp_manifest.unlink(missing_ok=True)
        if task:
            task.progress(100, stage="export.done", detail=target.name)
        return {
            "path": self.paths.relative(target),
            "abs_path": str(target),
            "size": target.stat().st_size,
            "filename": target.name,
            "folders": folders,
        }

    # --------------------------------------------------------------- import
    def read_manifest(self, archive: Path) -> dict:
        try:
            with zipfile.ZipFile(archive) as zf:
                names = set(zf.namelist())
                for candidate in (MANIFEST_NAME, "manifest.json", "launcher-profile.json"):
                    if candidate in names:
                        data = read_json_from_zip(zf, candidate)
                        if isinstance(data, dict) and data.get("format") == PACK_FORMAT:
                            return data
        except (zipfile.BadZipFile, OSError) as exc:
            raise ArchiveError(f"Не удалось прочитать архив: {exc}") from exc
        raise ArchiveError("В архиве нет манифеста сборки ML Launcher")

    def import_archive(self, archive: Path, *, name: str | None = None, task: Any = None) -> dict:
        if self.is_mrpack(archive):
            return self.import_mrpack(archive, name=name, task=task)
        manifest = self.read_manifest(archive)
        pack_profile = manifest.get("profile") or {}
        if not pack_profile.get("mc_version"):
            raise ArchiveError("В манифесте не указана версия Minecraft")

        payload = {
            "name": name or pack_profile.get("name") or "Импортированная сборка",
            "mc_version": pack_profile.get("mc_version"),
            "loader": pack_profile.get("loader") or "vanilla",
            "loader_version": pack_profile.get("loader_version") or "",
            "memory": pack_profile.get("memory") or {},
            "window": pack_profile.get("window") or {},
            "notes": pack_profile.get("notes") or "",
        }
        if task:
            task.progress(5, stage="import.profile")
        profile = self.app.profiles.create(payload)
        directory = self.paths.profile_dir(profile["id"])

        folders = manifest.get("folders") or list(PACK_FOLDERS)
        allowed = set(PACK_FOLDERS) | set(OPTIONAL_FOLDERS)
        prefixes = tuple(f"{folder}/" for folder in folders if folder in allowed) + ("options.txt",)

        if task:
            task.progress(15, stage="import.extract")

        def on_file(name: str, percent: int) -> None:
            if task:
                task.progress(15 + percent * 0.75, stage="import.extract", detail=name)

        try:
            extracted = extract_zip_safe(
                archive, directory, prefixes, on_file,
                guard=task.check_cancelled if task else None,
            )
        except UnsafeArchiveError as exc:
            self.app.profiles.delete(profile["id"])
            raise ArchiveError(str(exc)) from exc
        except TaskCancelled:
            self.app.profiles.delete(profile["id"])
            raise

        mods = manifest.get("mods") or []
        if isinstance(mods, list):
            folder = profile.get("dir") or profile["id"]
            imported = []
            for item in mods:
                if not isinstance(item, dict):
                    continue
                entry = dict(item)
                rel = str(entry.get("file") or "").replace("\\", "/")
                if rel.startswith("profiles/"):
                    parts = rel.split("/", 2)
                    rel = parts[2] if len(parts) == 3 else rel
                if rel:
                    entry["file"] = f"profiles/{folder}/{rel}"
                imported.append(entry)
            profile["mods"] = imported
            self.app.profiles.save(profile)
        profile["source_archive"] = archive.name
        self.app.profiles.save(profile)

        if task:
            task.progress(100, stage="import.done", detail=profile["id"])
        return {
            "profile": profile,
            "files": len(extracted),
            "needs_install": True,
        }

    # ------------------------------------------------------- modrinth packs
    def is_mrpack(self, archive: Path) -> bool:
        try:
            with zipfile.ZipFile(archive) as zf:
                return MRPACK_INDEX in set(zf.namelist())
        except (zipfile.BadZipFile, OSError):
            return False

    def read_mrpack_index(self, archive: Path) -> dict:
        try:
            with zipfile.ZipFile(archive) as zf:
                data = read_json_from_zip(zf, MRPACK_INDEX)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ArchiveError(f"Не удалось прочитать архив: {exc}") from exc
        if not isinstance(data, dict):
            raise ArchiveError("В архиве нет modrinth.index.json — это не сборка Modrinth")
        game = str(data.get("game") or "minecraft").lower()
        if game != "minecraft":
            raise ArchiveError(f"Сборки для {game} не поддерживаются")
        return data

    def import_mrpack(self, archive: Path, *, name: str | None = None, task: Any = None) -> dict:
        """Импортирует сборку Modrinth (.mrpack) в новый профиль."""
        index = self.read_mrpack_index(archive)
        dependencies = index.get("dependencies") or {}
        if not isinstance(dependencies, dict):
            dependencies = {}
        mc_version = str(dependencies.get("minecraft") or "").strip()
        if not mc_version:
            raise ArchiveError("В сборке не указана версия Minecraft")
        loader = "vanilla"
        loader_version = ""
        for key in ("neoforge", "forge", "fabric-loader", "quilt-loader"):
            value = str(dependencies.get(key) or "").strip()
            if not value:
                continue
            loader = MRPACK_LOADERS[key]
            loader_version = value
            break
        if loader == "quilt":
            raise ArchiveError("Сборки на Quilt не поддерживаются: нужен Fabric, Forge или NeoForge")

        payload = {
            "name": name or index.get("name") or "Сборка Modrinth",
            "mc_version": mc_version,
            "loader": loader,
            "loader_version": loader_version,
            "memory": {},
            "window": {},
            "notes": str(index.get("summary") or ""),
        }
        if task:
            task.progress(5, stage="import.profile")
        profile = self.app.profiles.create(payload)
        directory = self.paths.profile_dir(profile["id"])
        try:
            if task:
                task.progress(10, stage="import.overrides")
            try:
                self._extract_mrpack_overrides(
                    archive, directory, guard=task.check_cancelled if task else None
                )
            except UnsafeArchiveError as exc:
                raise ArchiveError(str(exc)) from exc

            files = [
                item for item in index.get("files") or []
                if isinstance(item, dict) and self._mrpack_client_file(item)
            ]
            entries: list[dict] = []
            total = len(files)
            guard = task.check_cancelled if task else None
            for position, item in enumerate(files, start=1):
                if guard:
                    guard()
                dest = self._mrpack_target(directory, item.get("path"))
                if dest is None:
                    raise ArchiveError(f"Небезопасный путь в сборке: {item.get('path')}")
                urls = [str(url) for url in item.get("downloads") or [] if url]
                if not urls:
                    continue
                if task:
                    task.progress(
                        10 + 80 * (position - 1) / max(total, 1),
                        stage="import.download",
                        detail=str(item.get("path")),
                    )
                hashes = item.get("hashes") or {}
                sha1 = str(hashes.get("sha1") or "").strip() or None
                self.app.http.download(
                    urls[0], dest, sha1=sha1, size=item.get("fileSize"), guard=guard
                )
                entry = self._mrpack_entry(dest, directory, urls[0], sha1)
                if entry:
                    entries.append(entry)

            current = self.app.profiles.get(profile["id"])
            known = {entry["file"] for entry in entries}
            existing = [
                mod for mod in current.get("mods") or []
                if isinstance(mod, dict) and mod.get("file") not in known
            ]
            current["mods"] = existing + entries
            current["source_archive"] = archive.name
            current["pack_format"] = "mrpack"
            self.app.profiles.save(current)
            profile = current
        except Exception:
            self.app.profiles.delete(profile["id"])
            raise

        if task:
            task.progress(100, stage="import.done", detail=profile["id"])
        return {
            "profile": profile,
            "files": total,
            "needs_install": True,
            "format": "mrpack",
        }

    @staticmethod
    def _mrpack_client_file(item: dict) -> bool:
        env = item.get("env") or {}
        if isinstance(env, dict) and str(env.get("client") or "").lower() == "unsupported":
            return False
        return True

    def _mrpack_target(self, directory: Path, raw: Any) -> Path | None:
        text = str(raw or "").replace("\\", "/").strip()
        parts = [part for part in text.split("/") if part not in ("", ".")]
        if not text or text.startswith("/") or ".." in parts or ":" in parts[0]:
            return None
        dest = self.paths.ensure(directory.joinpath(*parts))
        if dest != directory and directory not in dest.parents:
            return None
        return dest

    def _mrpack_entry(self, dest: Path, directory: Path, url: str, sha1: str | None) -> dict | None:
        try:
            relative = dest.relative_to(directory).as_posix()
        except ValueError:
            return None
        parts = relative.split("/")
        if len(parts) < 2:
            return None
        folder = parts[0]
        kind = MRPACK_KINDS.get(folder)
        if not kind:
            return None
        match = MODRINTH_CDN.match(url)
        return {
            "provider": "modrinth" if match else "mrpack",
            "project_id": match.group(1) if match else "",
            "version_id": match.group(2) if match else "",
            "name": dest.stem,
            "file": self.paths.relative(dest),
            "folder": folder,
            "kind": kind,
            "sha1": sha1 or "",
            "installed_at": now_iso(),
        }

    def _extract_mrpack_overrides(self, archive: Path, directory: Path, guard=None) -> int:
        """Копирует overrides/ и client-overrides/ в папку профиля без префикса."""
        count = 0
        with zipfile.ZipFile(archive) as zf:
            for prefix in MRPACK_OVERRIDES:
                head = prefix + "/"
                for info in zf.infolist():
                    if guard:
                        guard()
                    name = info.filename.replace("\\", "/")
                    if info.is_dir() or not name.startswith(head):
                        continue
                    relative = name[len(head):]
                    parts = [part for part in relative.split("/") if part not in ("", ".")]
                    if not parts or ".." in parts or ":" in parts[0]:
                        raise UnsafeArchiveError(f"Небезопасный путь в архиве: {name}")
                    dest = self.paths.ensure(directory.joinpath(*parts))
                    if directory not in dest.parents:
                        raise UnsafeArchiveError(f"Небезопасный путь в архиве: {name}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(dest, "wb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 256)
                    count += 1
        return count

    # --------------------------------------------------- modrinth pack search
    def modrinth_pack_url(self, reference: str) -> dict:
        """Находит файл .mrpack по ссылке на страницу Modrinth, слагу или URL файла."""
        text = str(reference or "").strip()
        if not text:
            raise ArchiveError("Укажите ссылку на сборку Modrinth")
        parsed = urllib.parse.urlsplit(text)
        host = (parsed.hostname or "").lower()
        if parsed.scheme in ("http", "https"):
            if parsed.path.lower().endswith(".mrpack"):
                return {"url": text, "filename": Path(parsed.path).name}
            if host not in MODRINTH_HOSTS:
                raise ArchiveError("Ссылка должна вести на modrinth.com или файл .mrpack")
            parts = [part for part in parsed.path.split("/") if part]
            if len(parts) < 2 or parts[0] != "modpack":
                raise ArchiveError("Ссылка должна вести на страницу сборки Modrinth")
            version = parts[3] if len(parts) >= 4 and parts[2] == "version" else None
            return self._modrinth_pack(parts[1], version)
        return self._modrinth_pack(text, None)

    def _modrinth_pack(self, slug: str, version: str | None) -> dict:
        project_url = f"{MODRINTH_API}/project/{urllib.parse.quote(slug, safe='')}"
        try:
            project = self.app.http.get_json(project_url)
        except Exception as exc:  # noqa: BLE001
            raise ArchiveError(f"Сборка не найдена на Modrinth: {exc}") from exc
        project_type = str((project or {}).get("project_type") or "")
        if project_type and project_type != "modpack":
            raise ArchiveError("Этот проект Modrinth не является сборкой")
        try:
            if version:
                chosen_list = [
                    self.app.http.get_json(
                        f"{project_url}/version/{urllib.parse.quote(str(version), safe='')}"
                    )
                ]
            else:
                chosen_list = self.app.http.get_json(f"{project_url}/version")
        except Exception as exc:  # noqa: BLE001
            raise ArchiveError(f"Не удалось получить версии сборки: {exc}") from exc
        versions = [item for item in chosen_list or [] if isinstance(item, dict)]
        if not versions:
            raise ArchiveError("У сборки нет опубликованных версий")
        chosen = versions[0]
        files = [f for f in chosen.get("files") or [] if isinstance(f, dict)]
        primary = [f for f in files if f.get("primary")] or files
        pack = next(
            (f for f in primary if str(f.get("filename") or "").lower().endswith(".mrpack")),
            primary[0] if primary else None,
        )
        if not pack or not pack.get("url"):
            raise ArchiveError("У версии сборки нет файла .mrpack")
        return {
            "url": str(pack["url"]),
            "filename": pack.get("filename") or f"{slug}.mrpack",
            "sha1": (pack.get("hashes") or {}).get("sha1"),
            "size": pack.get("size"),
            "title": (project or {}).get("title") or slug,
            "version": chosen.get("version_number") or chosen.get("name") or "",
            "project_id": (project or {}).get("id") or "",
        }

    # ------------------------------------------------------- missing content
    def missing_mods(self, profile: dict) -> list[dict]:
        missing = []
        for item in profile.get("mods") or []:
            relative = item.get("file")
            if not relative:
                continue
            try:
                path = self.app.mods.resolve_file(profile["id"], relative)
            except Exception:  # noqa: BLE001
                continue
            if not path.is_file():
                missing.append(item)
        return missing

    def restore_mods(self, profile_id: str, task: Any = None) -> list[str]:
        profile = self.app.profiles.get(profile_id)
        restored = []
        missing = self.missing_mods(profile)
        for index, item in enumerate(missing, start=1):
            if task:
                task.check_cancelled()
                task.progress(10 + 80 * index / max(len(missing), 1), stage="mods.restore",
                              detail=item.get("name") or item.get("project_id"))
            provider = str(item.get("provider") or "modrinth").lower()
            if provider not in ("modrinth", "curseforge") or not item.get("project_id"):
                # Файлы из .mrpack без ссылки на проект Modrinth восстановить
                # через API нельзя — они остаются как есть.
                continue
            try:
                self.app.mods.install(
                    profile_id,
                    provider,
                    str(item.get("project_id")),
                    version_id=item.get("version_id"),
                    kind=item.get("kind") or "mod",
                    task=None,
                )
                restored.append(item.get("file") or "")
            except Exception as exc:  # noqa: BLE001
                if task:
                    task.log(f"Не удалось восстановить {item.get('name')}: {exc}")
        if task:
            task.progress(100, stage="mods.restore_done", detail=str(len(restored)))
        return restored


def read_json_from_zip(zf: zipfile.ZipFile, name: str) -> Any:
    import json

    try:
        with zf.open(name) as fh:
            return json.loads(fh.read().decode("utf-8"))
    except (KeyError, ValueError):
        return None


def extract_zip_safe(
    archive: Path, target: Path, prefixes: tuple[str, ...], on_file=None, guard=None
) -> list[str]:
    extracted: list[str] = []
    target = target.resolve()
    with zipfile.ZipFile(archive) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        selected = [i for i in infos if i.filename.replace("\\", "/").startswith(prefixes)]
        for index, info in enumerate(selected, start=1):
            if guard:
                guard()
            name = info.filename.replace("\\", "/")
            dest = (target / name).resolve()
            try:
                dest.relative_to(target)
            except ValueError as exc:
                raise UnsafeArchiveError(f"Небезопасный путь в архиве: {name}") from exc
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 256)
            extracted.append(name)
            if on_file:
                on_file(name, int(index * 100 / max(len(selected), 1)))
    return extracted
