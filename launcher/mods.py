"""Интеграция с Modrinth и CurseForge: поиск, установка модов и ресурсов."""

from __future__ import annotations

import json
import re
import time
import tomllib
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from .tasks import TaskSlice
from .util import now_iso, read_json, safe_filename, sha1_file, write_json

MODRINTH_API = "https://api.modrinth.com/v2"
CURSEFORGE_API = "https://api.curseforge.com/v1"
CURSEFORGE_GAME_ID = 432
CF_LOADERS = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}
CF_LOADER_NAMES = {value: key for key, value in CF_LOADERS.items()}


def cf_loader_name(value: Any) -> str:
    """CurseForge отдаёт modLoader числом (1/4/5/6), иногда строкой."""
    if isinstance(value, int):
        return CF_LOADER_NAMES.get(value, "")
    text = str(value or "").strip().lower()
    if text.isdigit():
        return CF_LOADER_NAMES.get(int(text), "")
    return text


def curseforge_file_url(file_id: Any, filename: str) -> str:
    """Прямая ссылка CDN для файла, у которого API скрыл downloadUrl.

    Некоторые авторы запрещают сторонние загрузки, и CurseForge возвращает
    downloadUrl = null. Файл при этом доступен по прямой ссылке CDN, которую
    используют другие лаунчеры.
    """
    try:
        number = int(file_id)
    except (TypeError, ValueError):
        return ""
    name = str(filename or "").strip()
    if number <= 0 or not name:
        return ""
    return (
        "https://mediafilez.forgecdn.net/files/"
        f"{number // 1000}/{number % 1000}/{urllib.parse.quote(name, safe='')}"
    )
CF_CLASSES = {"mod": 6, "resourcepack": 12, "shader": 6552, "modpack": 4471}
FOLDERS = {
    "mod": "mods",
    "resourcepack": "resourcepacks",
    "shader": "shaderpacks",
}
# Индексы сортировки поиска Modrinth (параметр index в /v2/search).
MODRINTH_SORTS = ("relevance", "downloads", "follows", "newest", "updated")
MODRINTH_PROJECT_TYPES = {
    "mod": "mod",
    "resourcepack": "resourcepack",
    "shader": "shader",
    "modpack": "modpack",
}


class ModError(RuntimeError):
    pass


def normalize_type(kind: str) -> str:
    kind = str(kind or "mod").lower()
    return kind if kind in FOLDERS else "mod"


def project_type(kind: str) -> str:
    """Тип проекта в терминах Modrinth (mod, resourcepack, shader, modpack)."""
    return MODRINTH_PROJECT_TYPES.get(str(kind or "mod").lower(), "mod")


def version_compatible(version: dict, kind: str, mc: str, loader: str) -> bool:
    """Подходит ли версия проекта под версию Minecraft и загрузчик профиля."""
    game_versions = version.get("game_versions") or []
    if mc and mc not in game_versions:
        return False
    if project_type(kind) in ("mod", "modpack") and loader not in ("", "vanilla"):
        loaders = [str(item).lower() for item in version.get("loaders") or []]
        if loader.lower() not in loaders:
            return False
    return True


FORMAT_CODE = re.compile(r"§[0-9A-FK-ORa-fk-or]")


def flatten_chat(value: Any) -> str:
    """Склеивает текстовые компоненты Minecraft в обычную строку."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(flatten_chat(item) for item in value)
    if isinstance(value, dict):
        text = str(value.get("text") or value.get("translate") or "")
        extra = value.get("extra")
        return text + (flatten_chat(extra) if extra else "")
    return ""


def clean_display_name(value: Any) -> str:
    text = FORMAT_CODE.sub("", flatten_chat(value))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:120]


class ModService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths
        self._name_cache: dict[str, tuple[int, int, str]] = {}

    # ------------------------------------------------------------- profile
    def _context(self, profile: dict) -> dict[str, str]:
        return {
            "mc": str(profile.get("mc_version") or ""),
            "loader": str(profile.get("loader") or "vanilla").lower(),
        }

    def _folder(self, profile: dict, kind: str) -> Path:
        folder = self.paths.profile_dir(profile["id"]) / FOLDERS[normalize_type(kind)]
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # ------------------------------------------------------------- search
    def search(
        self,
        provider: str,
        query: str,
        *,
        kind: str = "mod",
        mc: str = "",
        loader: str = "vanilla",
        offset: int = 0,
        limit: int = 20,
        sort: str = "relevance",
        category: str = "",
    ) -> dict[str, Any]:
        provider = (provider or "modrinth").lower()
        kind = str(kind or "mod").lower()
        if kind != "modpack":
            kind = normalize_type(kind)
        if provider == "modrinth":
            return self._search_modrinth(
                query, kind, mc, loader, offset, limit, sort=sort, category=category
            )
        if provider == "curseforge":
            return self._search_curseforge(query, kind, mc, loader, offset, limit)
        raise ModError(f"Неизвестный источник: {provider}")

    def _search_modrinth(
        self, query: str, kind: str, mc: str, loader: str, offset: int, limit: int,
        *, sort: str = "relevance", category: str = "",
    ) -> dict[str, Any]:
        facets = [[f"project_type:{kind}"]]
        if mc:
            facets.append([f"versions:{mc}"])
        if kind in ("mod", "modpack") and loader not in ("", "vanilla"):
            facets.append([f"categories:{loader}"])
        category = str(category or "").strip().lower()
        if category:
            facets.append([f"categories:{category}"])
        index = str(sort or "relevance").strip().lower()
        if index not in MODRINTH_SORTS:
            index = "relevance"
        # Пустой запрос с «релевантностью» лучше показывать по популярности:
        # так каталог сразу открывается списком самых скачиваемых проектов.
        if not str(query or "").strip() and index == "relevance":
            index = "downloads"
        params = {
            "query": query or "",
            "limit": str(max(1, min(limit, 50))),
            "offset": str(max(0, offset)),
            "index": index,
            "facets": json.dumps(facets),
        }
        url = f"{MODRINTH_API}/search?" + urllib.parse.urlencode(params)
        data = self.app.http.get_json(url)
        hits = []
        for item in data.get("hits", []):
            hits.append({
                "provider": "modrinth",
                "id": item.get("project_id"),
                "slug": item.get("slug"),
                "name": item.get("title"),
                "description": item.get("description"),
                "icon": item.get("icon_url"),
                "downloads": item.get("downloads", 0),
                "follows": item.get("follows", 0),
                "author": item.get("author"),
                "categories": item.get("categories") or [],
                "versions": (item.get("versions") or [])[:8],
            })
        return {"provider": "modrinth", "total": data.get("total_hits", len(hits)), "hits": hits}

    def categories(self, kind: str = "mod") -> list[dict[str, Any]]:
        """Список категорий Modrinth для типа проекта (для фильтра поиска)."""
        kind = project_type(kind)
        cache = getattr(self, "_category_cache", None)
        if cache is None:
            cache = self._category_cache = {}
        now = time.time()
        cached = cache.get(kind)
        if cached and now - cached[0] < 3600:
            return cached[1]
        try:
            data = self.app.http.get_json(f"{MODRINTH_API}/tag/category")
        except Exception:  # noqa: BLE001
            return cached[1] if cached else []
        result = []
        for item in data or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("project_type") or "") != kind:
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            result.append({
                "name": name,
                "header": str(item.get("header") or ""),
                "icon": str(item.get("icon") or ""),
            })
        result.sort(key=lambda entry: (entry["header"], entry["name"]))
        cache[kind] = (now, result)
        return result

    def project_versions(
        self,
        provider: str,
        project_id: str,
        *,
        kind: str = "mod",
        mc: str = "",
        loader: str = "vanilla",
        compatible: bool = False,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Версии проекта Modrinth: выбор версии, changelog и зависимости.

        compatible=True оставляет только версии, подходящие под mc/loader
        (если они заданы). Список отсортирован от новых к старым, как его
        отдаёт API.
        """
        provider = (provider or "modrinth").lower()
        project_id = str(project_id or "").strip()
        if not project_id:
            raise ModError("Не указан проект")
        if provider != "modrinth":
            return {
                "provider": provider,
                "project_id": project_id,
                "versions": [],
                "total": 0,
                "compatible_total": 0,
                "dependency_titles": {},
                "supported": False,
            }
        kind = str(kind or "mod").lower()
        if kind != "modpack":
            kind = normalize_type(kind)
        mc = str(mc or "").strip()
        loader = str(loader or "vanilla").strip().lower()
        has_context = bool(mc) or (
            project_type(kind) in ("mod", "modpack") and loader not in ("", "vanilla")
        )
        raw = self.app.http.get_json(
            f"{MODRINTH_API}/project/{urllib.parse.quote(project_id, safe='')}/version"
        )
        if not isinstance(raw, list):
            raise ModError("Modrinth вернул некорректные данные версий")
        items: list[dict[str, Any]] = []
        compatible_total = 0
        for version in raw:
            if not isinstance(version, dict) or not version.get("id"):
                continue
            fits = version_compatible(version, kind, mc, loader)
            if fits:
                compatible_total += 1
            if compatible and has_context and not fits:
                continue
            items.append(self._map_version(version, fits))
        total = len(items)
        shown = items[: max(1, min(int(limit or 40), 100))]
        titles: dict[str, str] = {}
        dep_ids: list[str] = []
        for version in shown:
            for dep in version.get("dependencies") or []:
                dep_id = str(dep.get("project_id") or "")
                if dep_id and dep_id not in dep_ids:
                    dep_ids.append(dep_id)
        for chunk in _chunks(dep_ids, 100):
            try:
                projects = self.app.http.get_json(
                    f"{MODRINTH_API}/projects?ids="
                    + urllib.parse.quote(json.dumps(chunk), safe="")
                )
            except Exception:  # noqa: BLE001
                break
            for project in projects or []:
                if isinstance(project, dict) and project.get("id"):
                    titles[str(project["id"])] = str(project.get("title") or project["id"])
        return {
            "provider": "modrinth",
            "project_id": project_id,
            "versions": shown,
            "total": total,
            "compatible_total": compatible_total,
            "has_context": has_context,
            "dependency_titles": titles,
            "supported": True,
        }

    @staticmethod
    def _map_version(version: dict, fits: bool) -> dict[str, Any]:
        files = [item for item in version.get("files") or [] if isinstance(item, dict)]
        primary = next((item for item in files if item.get("primary")), files[0] if files else {})
        dependencies = []
        for dep in version.get("dependencies") or []:
            if not isinstance(dep, dict) or not dep.get("project_id"):
                continue
            dependencies.append({
                "project_id": str(dep.get("project_id")),
                "version_id": dep.get("version_id"),
                "dependency_type": str(dep.get("dependency_type") or "required"),
            })
        return {
            "id": str(version.get("id") or ""),
            "name": str(version.get("name") or ""),
            "version_number": str(version.get("version_number") or ""),
            "version_type": str(version.get("version_type") or "release"),
            "game_versions": [str(item) for item in version.get("game_versions") or []][:16],
            "loaders": [str(item) for item in version.get("loaders") or []],
            "date_published": str(version.get("date_published") or ""),
            "downloads": version.get("downloads", 0),
            "changelog": str(version.get("changelog") or "")[:8000],
            "filename": str(primary.get("filename") or ""),
            "file_size": primary.get("size") or 0,
            "sha1": str((primary.get("hashes") or {}).get("sha1") or ""),
            "dependencies": dependencies,
            "compatible": bool(fits),
        }

    def pack_details(self, provider: str, project_id: str) -> dict[str, Any]:
        """Подробности модпака для карточки в каталоге сборок."""
        provider = (provider or "").lower()
        project_id = str(project_id or "").strip()
        if not project_id:
            raise ModError("Не указана сборка")
        if provider == "modrinth":
            data = self.app.http.get_json(
                f"{MODRINTH_API}/project/{urllib.parse.quote(project_id, safe='')}"
            ) or {}
            if not isinstance(data, dict):
                raise ModError("Modrinth вернул некорректные данные")
            gallery = [
                {"url": str(item.get("url")), "title": str(item.get("title") or "")}
                for item in data.get("gallery") or []
                if isinstance(item, dict) and item.get("url")
            ]
            slug = str(data.get("slug") or "")
            return {
                "provider": "modrinth",
                "id": str(data.get("id") or project_id),
                "slug": slug,
                "name": str(data.get("title") or ""),
                "icon": str(data.get("icon_url") or ""),
                "summary": str(data.get("description") or ""),
                "description": str(data.get("body") or data.get("description") or "")[:20000],
                "downloads": data.get("downloads", 0),
                "follows": data.get("followers", 0),
                "categories": data.get("categories") or [],
                "game_versions": (data.get("game_versions") or [])[:16],
                "loaders": data.get("loaders") or [],
                "license": str((data.get("license") or {}).get("name") or ""),
                "published": str(data.get("published") or ""),
                "updated": str(data.get("updated") or ""),
                "links": {
                    "website": f"https://modrinth.com/modpack/{slug}" if slug else "",
                    "source": str(data.get("source_url") or ""),
                    "issues": str(data.get("issues_url") or ""),
                },
                "gallery": gallery[:6],
            }
        if provider == "curseforge":
            headers = self._cf_headers()
            data = self.app.http.get_json(
                f"{CURSEFORGE_API}/mods/{urllib.parse.quote(project_id, safe='')}",
                headers=headers,
            ) or {}
            mod = (data.get("data") if isinstance(data, dict) else None) or {}
            description = str(mod.get("summary") or "")
            try:
                raw = self.app.http.get_json(
                    f"{CURSEFORGE_API}/mods/{urllib.parse.quote(project_id, safe='')}/description",
                    headers=headers,
                ) or {}
                html = str(raw.get("data") or "")
                if html:
                    description = html[:20000]
            except Exception:  # noqa: BLE001
                pass
            gallery = [
                {"url": str(item.get("thumbnailUrl") or item.get("url") or ""),
                 "title": str(item.get("title") or "")}
                for item in mod.get("screenshots") or []
                if isinstance(item, dict) and (item.get("thumbnailUrl") or item.get("url"))
            ]
            versions: list[str] = []
            loaders: list[str] = []
            for entry in mod.get("latestFilesIndexes") or []:
                if not isinstance(entry, dict):
                    continue
                version = str(entry.get("gameVersion") or "")
                if version and version not in versions:
                    versions.append(version)
                loader = cf_loader_name(entry.get("modLoader"))
                if loader and loader not in loaders:
                    loaders.append(loader)
            links = mod.get("links") or {}
            return {
                "provider": "curseforge",
                "id": str(mod.get("id") or project_id),
                "slug": str(mod.get("slug") or ""),
                "name": str(mod.get("name") or ""),
                "icon": str((mod.get("logo") or {}).get("thumbnailUrl") or ""),
                "summary": str(mod.get("summary") or ""),
                "description": description,
                "downloads": mod.get("downloadCount", 0),
                "follows": mod.get("thumbsUpCount", 0),
                "categories": [str(c.get("name")) for c in mod.get("categories") or []
                               if isinstance(c, dict) and c.get("name")],
                "game_versions": versions[:16],
                "loaders": loaders,
                "license": "",
                "published": str(mod.get("dateCreated") or ""),
                "updated": str(mod.get("dateModified") or ""),
                "links": {
                    "website": str(links.get("websiteUrl") or ""),
                    "source": str(links.get("sourceUrl") or ""),
                    "issues": str(links.get("issuesUrl") or ""),
                },
                "gallery": gallery[:6],
            }
        raise ModError(f"Неизвестный источник: {provider}")

    def project_icon(self, provider: str, project_id: str) -> str:
        """Иконка проекта для наследования профилем при установке сборки."""
        provider = (provider or "").lower()
        project_id = str(project_id or "").strip()
        if not project_id:
            return ""
        try:
            if provider == "modrinth":
                data = self.app.http.get_json(
                    f"{MODRINTH_API}/project/{urllib.parse.quote(project_id, safe='')}"
                ) or {}
                return str(data.get("icon_url") or "")
            if provider == "curseforge":
                data = self.app.http.get_json(
                    f"{CURSEFORGE_API}/mods/{urllib.parse.quote(project_id, safe='')}",
                    headers=self._cf_headers(),
                ) or {}
                mod = (data.get("data") if isinstance(data, dict) else None) or {}
                return str((mod.get("logo") or {}).get("thumbnailUrl") or "")
        except Exception:  # noqa: BLE001
            return ""
        return ""

    def _cf_headers(self) -> dict[str, str]:
        key = str(self.app.config.get("curseforge_api_key") or "").strip()
        if not key:
            raise ModError(
                "Для CurseForge нужен API-ключ: добавьте его в настройках лаунчера."
            )
        return {"x-api-key": key, "Accept": "application/json"}

    def _search_curseforge(
        self, query: str, kind: str, mc: str, loader: str, offset: int, limit: int
    ) -> dict[str, Any]:
        params = {
            "gameId": str(CURSEFORGE_GAME_ID),
            "classId": str(CF_CLASSES.get(kind, 6)),
            "searchFilter": query or "",
            "sortField": "2",
            "sortOrder": "desc",
            "index": str(max(0, offset)),
            "pageSize": str(max(1, min(limit, 50))),
        }
        if mc:
            params["gameVersion"] = mc
        if kind in ("mod", "modpack") and loader in CF_LOADERS:
            params["modLoaderType"] = str(CF_LOADERS[loader])
        url = f"{CURSEFORGE_API}/mods/search?" + urllib.parse.urlencode(params)
        data = self.app.http.get_json(url, headers=self._cf_headers())
        hits = []
        for item in data.get("data", []):
            links = item.get("links") or {}
            latest = next(
                (entry for entry in item.get("latestFilesIndexes") or [] if isinstance(entry, dict)),
                {},
            )
            hits.append({
                "provider": "curseforge",
                "id": item.get("id"),
                "slug": item.get("slug"),
                "name": item.get("name"),
                "description": item.get("summary"),
                "icon": (item.get("logo") or {}).get("thumbnailUrl"),
                "downloads": item.get("downloadCount", 0),
                "author": ", ".join(a.get("name", "") for a in item.get("authors") or []),
                "categories": [c.get("name") for c in item.get("categories") or []],
                "versions": [v for v in (item.get("latestFilesIndexes") or [])][:8],
                "file_id": latest.get("fileId"),
                "file_name": latest.get("filename"),
                "mc": latest.get("gameVersion") or "",
                "website": links.get("websiteUrl"),
            })
        total = ((data.get("pagination") or {}).get("totalCount")) or len(hits)
        return {"provider": "curseforge", "total": total, "hits": hits}

    # --------------------------------------------------------- install flow
    def install(
        self,
        profile_id: str,
        provider: str,
        project_id: str,
        *,
        version_id: str | None = None,
        kind: str = "mod",
        task: Any = None,
    ) -> dict:
        profile = self.app.profiles.get(profile_id)
        provider = (provider or "modrinth").lower()
        kind = normalize_type(kind)
        context = self._context(profile)
        if provider == "modrinth":
            return self._install_modrinth(profile, project_id, version_id, kind, context, task)
        if provider == "curseforge":
            return self._install_curseforge(profile, int(project_id), version_id, kind, context, task)
        raise ModError(f"Неизвестный источник: {provider}")

    def _install_modrinth(
        self, profile: dict, project_id: str, version_id: str | None, kind: str,
        context: dict, task: Any, depth: int = 0,
    ) -> dict:
        if depth > 4:
            raise ModError("Слишком глубокая цепочка зависимостей")
        versions = self.app.http.get_json(f"{MODRINTH_API}/project/{project_id}/version")
        chosen = None
        for candidate in versions:
            if version_id and candidate.get("id") != version_id:
                continue
            if not version_id:
                if not version_compatible(candidate, kind, context["mc"], context["loader"]):
                    continue
            chosen = candidate
            break
        if not chosen:
            raise ModError("Нет подходящей версии файла для этой версии Minecraft/загрузчика")

        files = [f for f in chosen.get("files") or [] if f.get("primary")] or chosen.get("files") or []
        if not files:
            raise ModError("У версии нет файлов")
        file = files[0]
        folder = self._folder(profile, kind)
        filename = safe_filename(file.get("filename") or f"{project_id}.jar")
        dest = folder / filename
        if task:
            task.progress(20, stage="mods.download", detail=filename)
        self.app.http.download(
            file["url"], dest,
            sha1=(file.get("hashes") or {}).get("sha1"),
            size=file.get("size"),
            guard=task.check_cancelled if task else None,
        )
        entry = {
            "provider": "modrinth",
            "project_id": project_id,
            "version_id": chosen.get("id"),
            "name": chosen.get("name") or project_id,
            "file": self.paths.relative(dest),
            "folder": FOLDERS[kind],
            "kind": kind,
            "sha1": (file.get("hashes") or {}).get("sha1") or sha1_file(dest),
            "installed_at": now_iso(),
        }
        self._record(profile, entry)

        # зависимости (только обязательные)
        dependencies = [
            dep for dep in chosen.get("dependencies") or []
            if dep.get("dependency_type") == "required" and dep.get("project_id")
        ]
        for dep in dependencies:
            if self._already_installed(profile, "modrinth", dep["project_id"]):
                continue
            if task:
                task.progress(50, stage="mods.dependencies", detail=dep["project_id"])
            try:
                self._install_modrinth(
                    profile, dep["project_id"], dep.get("version_id"), kind, context, task, depth + 1
                )
            except Exception as exc:  # noqa: BLE001
                if task:
                    task.log(f"Зависимость {dep['project_id']} не установлена: {exc}")
        if task:
            task.progress(100, stage="mods.done", detail=filename)
        return entry

    def _install_curseforge(
        self, profile: dict, mod_id: int, file_id: str | None, kind: str,
        context: dict, task: Any, depth: int = 0,
    ) -> dict:
        if depth > 4:
            raise ModError("Слишком глубокая цепочка зависимостей")
        params = {"pageSize": "50"}
        if context["mc"]:
            params["gameVersion"] = context["mc"]
        if kind == "mod" and context["loader"] in CF_LOADERS:
            params["modLoaderType"] = str(CF_LOADERS[context["loader"]])
        data = self.app.http.get_json(
            f"{CURSEFORGE_API}/mods/{mod_id}/files?" + urllib.parse.urlencode(params),
            headers=self._cf_headers(),
        )
        files = data.get("data") or []
        chosen = None
        for item in files:
            if file_id and str(item.get("id")) != str(file_id):
                continue
            chosen = item
            break
        if not chosen:
            raise ModError("Нет файла, совместимого с профилем")
        url = chosen.get("downloadUrl") or curseforge_file_url(
            chosen.get("id"), chosen.get("fileName")
        )
        if not url:
            raise ModError("Автор мода запретил прямое скачивание через API CurseForge")
        folder = self._folder(profile, kind)
        filename = safe_filename(chosen.get("fileName") or f"{mod_id}.jar")
        dest = folder / filename
        if task:
            task.progress(20, stage="mods.download", detail=filename)
        self.app.http.download(
            url, dest,
            sha1=self._curseforge_sha1(chosen),
            size=chosen.get("fileLength"),
            guard=task.check_cancelled if task else None,
        )
        entry = {
            "provider": "curseforge",
            "project_id": str(mod_id),
            "version_id": str(chosen.get("id")),
            "name": chosen.get("displayName") or filename,
            "file": self.paths.relative(dest),
            "folder": FOLDERS[kind],
            "kind": kind,
            "sha1": sha1_file(dest),
            "installed_at": now_iso(),
        }
        self._record(profile, entry)

        for dep in chosen.get("dependencies") or []:
            if dep.get("relationType") != 3 or not dep.get("modId"):
                continue
            dep_id = str(dep["modId"])
            if self._already_installed(profile, "curseforge", dep_id):
                continue
            if task:
                task.progress(50, stage="mods.dependencies", detail=dep_id)
            try:
                self._install_curseforge(profile, int(dep_id), None, kind, context, task, depth + 1)
            except Exception as exc:  # noqa: BLE001
                if task:
                    task.log(f"Зависимость {dep_id} не установлена: {exc}")
        if task:
            task.progress(100, stage="mods.done", detail=filename)
        return entry

    # ---------------------------------------------------------------- state
    def resolve_file(self, profile_id: str, relative: str) -> Path:
        """Понимает и корневые (profiles/<id>/...), и профильные (mods/...) пути.

        Старые записи могли хранить папку профиля по id (profiles/p7d9...).
        После перехода на человеческие имена такие пути перенаправляются
        в актуальную папку профиля.
        """
        base = self.paths.profile_dir(profile_id)
        relative = str(relative or "").replace("\\", "/")
        if relative.startswith("profiles/"):
            parts = relative.split("/", 2)
            if len(parts) == 3 and parts[2]:
                target = self.paths.ensure(base / parts[2])
            else:
                target = self.paths.ensure(self.paths.root / relative)
        else:
            target = self.paths.ensure(base / relative)
        if target != base and base not in target.parents:
            raise ModError("Файл вне папки профиля")
        return target

    def _curseforge_sha1(self, file: dict) -> str | None:
        hashes = file.get("hashes") or []
        if isinstance(hashes, dict):
            item = hashes.get(1) or hashes.get("1")
            return item.get("value") if isinstance(item, dict) else None
        for item in hashes:
            if isinstance(item, dict) and int(item.get("algo") or 0) == 1:
                return item.get("value")
        return None

    def _record(self, profile: dict, entry: dict) -> None:
        mods = [m for m in profile.get("mods") or [] if m.get("file") != entry["file"]]
        mods.append(entry)
        profile["mods"] = mods
        self.app.profiles.save(profile)

    def _already_installed(self, profile: dict, provider: str, project_id: str) -> bool:
        for item in profile.get("mods") or []:
            if item.get("provider") == provider and str(item.get("project_id")) == str(project_id):
                return True
        return False

    def _display_name(self, path: Path) -> str:
        """Название из метаданных мода/пакета, а не имя файла."""
        try:
            stat = path.stat()
        except OSError:
            return ""
        key = str(path)
        cached = self._name_cache.get(key)
        if cached and cached[0] == stat.st_size and cached[1] == stat.st_mtime_ns:
            return cached[2]
        name = self._read_display_name(path)
        if len(self._name_cache) > 2000:
            self._name_cache.clear()
        self._name_cache[key] = (stat.st_size, stat.st_mtime_ns, name)
        return name

    @staticmethod
    def _read_display_name(path: Path) -> str:
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())

                def read_json_entry(entry: str) -> Any:
                    try:
                        return json.loads(archive.read(entry).decode("utf-8", "ignore"))
                    except (KeyError, ValueError):
                        return None

                if "fabric.mod.json" in names:
                    data = read_json_entry("fabric.mod.json")
                    if isinstance(data, dict):
                        name = clean_display_name(data.get("name") or data.get("id"))
                        if name:
                            return name

                if "quilt.mod.json" in names:
                    data = read_json_entry("quilt.mod.json")
                    loader = (data or {}).get("quilt_loader") if isinstance(data, dict) else {}
                    metadata = (loader or {}).get("metadata") or {}
                    name = clean_display_name(metadata.get("name") or loader.get("id"))
                    if name:
                        return name

                for entry in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                    if entry not in names:
                        continue
                    try:
                        data = tomllib.loads(archive.read(entry).decode("utf-8", "ignore"))
                    except (KeyError, ValueError):
                        continue
                    mods = data.get("mods") or []
                    if mods and isinstance(mods[0], dict):
                        name = clean_display_name(mods[0].get("displayName"))
                        if name:
                            return name

                if "pack.mcmeta" in names:
                    data = read_json_entry("pack.mcmeta")
                    pack = (data or {}).get("pack") if isinstance(data, dict) else {}
                    name = clean_display_name((pack or {}).get("description"))
                    if name:
                        return name

                if "mcmod.info" in names:
                    data = read_json_entry("mcmod.info")
                    entries = data.get("modList") if isinstance(data, dict) else data
                    if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                        name = clean_display_name(entries[0].get("name"))
                        if name:
                            return name
        except (zipfile.BadZipFile, OSError, ValueError):
            return ""
        return ""

    def list_installed(self, profile_id: str) -> list[dict]:
        profile = self.app.profiles.get(profile_id)
        directory = self.paths.profile_dir(profile_id)
        known: dict[str, dict] = {}
        for item in profile.get("mods") or []:
            if not isinstance(item, dict) or not item.get("file"):
                continue
            try:
                key = self.paths.relative(self.resolve_file(profile_id, item["file"]))
            except Exception:  # noqa: BLE001
                key = str(item["file"]).replace("\\", "/")
            known[key] = item
        result = []
        for folder_name in set(FOLDERS.values()):
            folder = directory / folder_name
            if not folder.is_dir():
                continue
            for file in sorted(folder.iterdir()):
                if not file.is_file():
                    continue
                rel = self.paths.relative(file)
                meta = known.get(rel)
                stored = str((meta or {}).get("name") or "").strip()
                # У импортированных сборок имя взято из файла: подставляем
                # настоящее название из fabric.mod.json / mods.toml / pack.mcmeta.
                if not stored or stored in (file.name, file.stem):
                    display = self._display_name(file) or stored or file.stem
                else:
                    display = stored
                result.append({
                    "file": rel,
                    "filename": file.name,
                    "folder": folder_name,
                    "size": file.stat().st_size,
                    "provider": (meta or {}).get("provider"),
                    "name": display,
                    "version_id": (meta or {}).get("version_id"),
                    "project_id": (meta or {}).get("project_id"),
                })
        return result

    def icons(self, profile_id: str) -> dict[str, str]:
        """Иконки проектов для установленных файлов (кэш + пачечные запросы).

        Modrinth отдаёт до 100 проектов одним запросом, CurseForge — до 50.
        Ответы кэшируются в cache/mod_icons.json, включая пустые значения,
        чтобы не дёргать API повторно для модов без иконки.
        """
        profile = self.app.profiles.get(profile_id)
        cache_file = self.paths.cache / "mod_icons.json"
        cached = read_json(cache_file, {}) or {}
        if not isinstance(cached, dict):
            cached = {}

        wanted: dict[str, tuple[str, str]] = {}
        for item in profile.get("mods") or []:
            if not isinstance(item, dict):
                continue
            project = str(item.get("project_id") or "").strip()
            provider = str(item.get("provider") or "").strip().lower()
            if not project or provider not in ("modrinth", "curseforge"):
                continue
            wanted[f"{provider}:{project}"] = (provider, project)

        missing_modrinth = [
            project for key, (provider, project) in wanted.items()
            if provider == "modrinth" and key not in cached
        ]
        missing_cf = [
            project for key, (provider, project) in wanted.items()
            if provider == "curseforge" and key not in cached
        ]
        changed = False

        for chunk in _chunks(missing_modrinth, 100):
            try:
                data = self.app.http.get_json(
                    f"{MODRINTH_API}/projects?ids="
                    + urllib.parse.quote(json.dumps(chunk), safe="")
                )
            except Exception:  # noqa: BLE001
                continue
            found = {
                str(project.get("id")): str(project.get("icon_url") or "")
                for project in data or []
                if isinstance(project, dict) and project.get("id")
            }
            for project in chunk:
                cached[f"modrinth:{project}"] = found.get(project, "")
                changed = True

        key_set = str(self.app.config.get("curseforge_api_key") or "").strip()
        if missing_cf and key_set:
            for chunk in _chunks(missing_cf, 50):
                ids = [int(value) for value in chunk if str(value).isdigit()]
                if not ids:
                    continue
                try:
                    data = self.app.http.post_json(
                        f"{CURSEFORGE_API}/mods", {"modIds": ids},
                        headers=self._cf_headers(),
                    )
                except Exception:  # noqa: BLE001
                    continue
                found = {
                    str(mod.get("id")): str((mod.get("logo") or {}).get("thumbnailUrl") or "")
                    for mod in (data or {}).get("data") or []
                    if isinstance(mod, dict) and mod.get("id") is not None
                }
                for project in chunk:
                    cached[f"curseforge:{project}"] = found.get(project, "")
                    changed = True

        if changed:
            try:
                write_json(cache_file, cached)
            except OSError:
                pass

        return {key: cached[key] for key in wanted if cached.get(key)}

    def check_updates(self, profile_id: str) -> dict[str, Any]:
        """Ищет обновления установленных модов, ресурспаков и шейдеров."""
        profile = self.app.profiles.get(profile_id)
        context = self._context(profile)
        entries: list[dict[str, Any]] = []
        for item in profile.get("mods") or []:
            if not isinstance(item, dict) or not item.get("file"):
                continue
            provider = str(item.get("provider") or "").lower()
            project = str(item.get("project_id") or "").strip()
            if provider not in ("modrinth", "curseforge") or not project:
                continue
            try:
                path = self.resolve_file(profile_id, item["file"])
            except Exception:  # noqa: BLE001
                continue
            if not path.is_file():
                continue
            sha1 = str(item.get("sha1") or "").strip().lower() or sha1_file(path)
            if not sha1:
                continue
            entries.append({
                "item": item,
                "provider": provider,
                "project": project,
                "kind": normalize_type(item.get("kind") or "mod"),
                "sha1": sha1,
            })

        updates: list[dict[str, Any]] = []
        errors = 0
        modrinth = [entry for entry in entries if entry["provider"] == "modrinth"]
        curseforge = [entry for entry in entries if entry["provider"] == "curseforge"]
        if modrinth:
            try:
                updates.extend(self._check_modrinth_updates(modrinth, context))
            except Exception:  # noqa: BLE001
                errors += 1
        if curseforge:
            try:
                updates.extend(self._check_curseforge_updates(curseforge, context))
            except Exception:  # noqa: BLE001
                errors += 1
        updates.sort(key=lambda entry: str(entry.get("name") or "").lower())
        return {"updates": updates, "count": len(updates), "errors": errors}

    def _check_modrinth_updates(self, entries: list[dict], context: dict) -> list[dict]:
        result: list[dict] = []
        groups: dict[str, list[dict]] = {"mod": [], "other": []}
        for entry in entries:
            groups["mod" if entry["kind"] == "mod" else "other"].append(entry)
        for group, group_entries in groups.items():
            if not group_entries:
                continue
            for chunk in _chunks([entry["sha1"] for entry in group_entries], 100):
                payload: dict[str, Any] = {"hashes": chunk, "algorithm": "sha1"}
                if context["mc"]:
                    payload["game_versions"] = [context["mc"]]
                if group == "mod" and context["loader"] not in ("", "vanilla"):
                    payload["loaders"] = [context["loader"]]
                try:
                    data = self.app.http.post_json(
                        f"{MODRINTH_API}/version_files/update", payload
                    )
                except Exception:  # noqa: BLE001
                    continue
                if not isinstance(data, dict):
                    continue
                by_hash = {entry["sha1"]: entry for entry in group_entries}
                for sha, version in data.items():
                    entry = by_hash.get(str(sha).lower())
                    if not entry or not isinstance(version, dict):
                        continue
                    files = [f for f in version.get("files") or [] if isinstance(f, dict)]
                    if not files:
                        continue
                    if any(
                        str((f.get("hashes") or {}).get("sha1") or "").lower() == entry["sha1"]
                        for f in files
                    ):
                        continue
                    primary = next((f for f in files if f.get("primary")), files[0])
                    item = entry["item"]
                    result.append({
                        "file": item["file"],
                        "name": item.get("name") or entry["project"],
                        "provider": "modrinth",
                        "project_id": entry["project"],
                        "kind": entry["kind"],
                        "installed_version": str(item.get("version_id") or ""),
                        "version_id": str(version.get("id") or ""),
                        "version_name": str(
                            version.get("name") or version.get("version_number") or ""
                        ),
                        "filename": str(primary.get("filename") or ""),
                    })
        return result

    def _check_curseforge_updates(self, entries: list[dict], context: dict) -> list[dict]:
        ids: list[int] = []
        for entry in entries:
            try:
                ids.append(int(entry["project"]))
            except (TypeError, ValueError):
                continue
        if not ids:
            return []
        found: dict[str, dict] = {}
        for chunk in _chunks(ids, 50):
            try:
                data = self.app.http.post_json(
                    f"{CURSEFORGE_API}/mods",
                    {"modIds": chunk},
                    headers=self._cf_headers(),
                )
            except Exception:  # noqa: BLE001
                continue
            for mod in (data or {}).get("data") or []:
                if isinstance(mod, dict) and mod.get("id") is not None:
                    found[str(mod["id"])] = mod
        result: list[dict] = []
        for entry in entries:
            mod = found.get(entry["project"])
            if not mod:
                continue
            candidates = []
            for index in mod.get("latestFilesIndexes") or []:
                if not isinstance(index, dict):
                    continue
                if context["mc"] and str(index.get("gameVersion") or "") != context["mc"]:
                    continue
                loader = cf_loader_name(index.get("modLoader"))
                if (
                    entry["kind"] == "mod"
                    and context["loader"] not in ("", "vanilla")
                    and loader != context["loader"]
                ):
                    continue
                candidates.append(index)
            if not candidates:
                continue
            chosen = candidates[0]
            latest_file = str(chosen.get("fileId") or "")
            if not latest_file:
                continue
            item = entry["item"]
            if str(item.get("version_id") or "") == latest_file:
                continue
            result.append({
                "file": item["file"],
                "name": item.get("name") or entry["project"],
                "provider": "curseforge",
                "project_id": entry["project"],
                "kind": entry["kind"],
                "installed_version": str(item.get("version_id") or ""),
                "version_id": latest_file,
                "version_name": str(chosen.get("filename") or ""),
                "filename": str(chosen.get("filename") or ""),
            })
        return result

    def update(self, profile_id: str, relative_file: str, task: Any = None) -> dict[str, Any]:
        """Обновляет один установленный файл до последней совместимой версии."""
        profile = self.app.profiles.get(profile_id)
        item = next(
            (entry for entry in profile.get("mods") or []
             if isinstance(entry, dict) and entry.get("file") == relative_file),
            None,
        )
        if not item:
            raise ModError("Файл не найден в профиле")
        provider = str(item.get("provider") or "").lower()
        project = str(item.get("project_id") or "").strip()
        if provider not in ("modrinth", "curseforge") or not project:
            raise ModError("Для этого файла нет источника обновлений")
        kind = normalize_type(item.get("kind") or "mod")
        if task:
            task.progress(1, stage="mods.update", detail=item.get("name") or relative_file)
        entry = self.install(profile_id, provider, project, kind=kind, task=task)
        new_file = str(entry.get("file") or "")
        if new_file and new_file != relative_file:
            old_path = self.resolve_file(profile_id, relative_file)
            current = self.app.profiles.get(profile_id)
            current["mods"] = [
                mod for mod in current.get("mods") or []
                if not isinstance(mod, dict) or mod.get("file") != relative_file
            ]
            self.app.profiles.save(current)
            try:
                old_path.unlink(missing_ok=True)
            except OSError:
                pass
        return {
            "file": new_file,
            "name": entry.get("name") or item.get("name") or "",
            "version_id": entry.get("version_id") or "",
        }

    def update_all(self, profile_id: str, task: Any = None) -> dict[str, Any]:
        updates = self.check_updates(profile_id)["updates"]
        total = len(updates)
        if task:
            task.progress(1, stage="mods.updates", detail=str(total))
        done = 0
        for index, update in enumerate(updates, start=1):
            if task:
                task.check_cancelled()
            start = 1 + 98 * (index - 1) / max(total, 1)
            end = 1 + 98 * index / max(total, 1)
            try:
                self.update(profile_id, update["file"], TaskSlice(task, start, end) if task else None)
                done += 1
            except Exception as exc:  # noqa: BLE001
                if task:
                    task.log(f"{update.get('name') or update['file']}: {exc}")
        if task:
            task.progress(100, stage="mods.done", detail=str(done))
        return {"updated": done, "total": total}

    def remove(self, profile_id: str, relative_file: str) -> None:
        profile = self.app.profiles.get(profile_id)
        target = self.resolve_file(profile_id, relative_file)
        normalized = self.paths.relative(target)
        if target.is_file():
            target.unlink()
        kept = []
        for item in profile.get("mods") or []:
            if not isinstance(item, dict):
                continue
            if item.get("file") in (relative_file, normalized):
                continue
            try:
                same = self.resolve_file(profile_id, item.get("file") or "") == target
            except Exception:  # noqa: BLE001
                same = False
            if not same:
                kept.append(item)
        profile["mods"] = kept
        self.app.profiles.save(profile)


def _chunks(values: list[str], size: int):
    for index in range(0, len(values), size):
        yield values[index:index + size]

