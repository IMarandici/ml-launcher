"""Официальный манифест Mojang, библиотеки, ассеты и natives."""

from __future__ import annotations

import os
import platform
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .paths import Paths, validate_id
from .util import read_json, sha1_file, verify_file, write_json

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
RESOURCES_URL = "https://resources.download.minecraft.net"
LIBRARIES_URL = "https://libraries.minecraft.net"
MANIFEST_TTL = 15 * 60
BOOTSTRAP_MAIN = "cpw.mods.bootstraplauncher.BootstrapLauncher"


@dataclass
class Library:
    name: str
    path: Path
    url: str | None = None
    sha1: str | None = None
    size: int | None = None
    is_native: bool = False

    def to_dict(self, paths: Paths) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": paths.relative(self.path),
            "url": self.url,
            "sha1": self.sha1,
            "size": self.size,
            "is_native": self.is_native,
        }


@dataclass
class ResolvedVersion:
    id: str
    kind: str
    main_class: str
    libraries: list[Library] = field(default_factory=list)
    minecraft_arguments: str = ""
    arguments: dict[str, list] = field(default_factory=dict)
    asset_index_id: str = ""
    asset_index_url: str = ""
    asset_index_sha1: str = ""
    assets_root: Path | None = None
    client_jar: Path | None = None
    launch_jar: Path | None = None
    java_major: int = 8
    natives_dir: Path | None = None
    inherits_from: str | None = None
    legacy_forge: bool = False
    fml_libs: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def to_dict(self, paths: Paths) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "main_class": self.main_class,
            "libraries": [lib.to_dict(paths) for lib in self.libraries],
            "asset_index": self.asset_index_id,
            "asset_index_url": self.asset_index_url,
            "asset_index_sha1": self.asset_index_sha1,
            "client_jar": paths.relative(self.client_jar) if self.client_jar else None,
            "launch_jar": paths.relative(self.launch_jar) if self.launch_jar else None,
            "java_major": self.java_major,
            "natives_dir": paths.relative(self.natives_dir) if self.natives_dir else None,
            "minecraft_arguments": self.minecraft_arguments,
            "arguments": self.arguments,
            "inherits_from": self.inherits_from,
        }


# --------------------------------------------------------------------- rules
def os_name() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "osx"
    return "linux"


def os_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    return "x86"


def _rule_matches(rule: dict, features: dict[str, bool]) -> bool:
    os_rule = rule.get("os")
    if os_rule:
        if os_rule.get("name") and os_rule["name"] != os_name():
            return False
        arch = os_rule.get("arch")
        if arch and arch != os_arch():
            return False
        version = os_rule.get("version")
        if version:
            try:
                if not re.search(version, platform.release()):
                    return False
            except re.error:
                return False
    if "features" in rule:
        for key, expected in (rule.get("features") or {}).items():
            if bool(features.get(key)) != bool(expected):
                return False
    return True


def rules_allow(rules: Iterable[dict] | None, features: dict[str, bool] | None = None) -> bool:
    features = features or {}
    items = list(rules or [])
    if not items:
        return True
    allowed = False
    for rule in items:
        if _rule_matches(rule, features):
            allowed = rule.get("action") == "allow"
    return allowed


def rule_os_key() -> str:
    return {"windows": "windows", "osx": "osx"}.get(os_name(), "linux")


def library_key(name: str) -> str:
    """Ключ дедупликации: group:artifact[:classifier], версия не учитывается."""
    parts = name.split("@")[0].split(":")
    classifier = parts[3] if len(parts) > 3 else ""
    return f"{parts[0]}:{parts[1]}:{classifier}"


def maven_path(name: str) -> str:
    """org.lwjgl:lwjgl:3.3.2[:natives-windows][@jar] -> относительный путь."""
    extension = "jar"
    if "@" in name:
        name, extension = name.split("@", 1)
    parts = name.split(":")
    group = parts[0]
    artifact = parts[1]
    version = parts[2] if len(parts) > 2 else ""
    classifier = ""
    for extra in parts[3:]:
        if extra:
            classifier = extra
            break
    filename = f"{artifact}-{version}" + (f"-{classifier}" if classifier else "") + f".{extension}"
    return f"{group.replace('.', '/')}/{artifact}/{version}/{filename}"


def _library_from_download(name: str, download: dict, paths: Paths, base: str | None = None) -> Library | None:
    rel = download.get("path") or maven_path(name)
    if not rel:
        return None
    dest = paths.libraries.joinpath(*rel.split("/"))
    return Library(
        name=name,
        path=paths.ensure(dest),
        url=download.get("url"),
        sha1=download.get("sha1"),
        size=download.get("size"),
    )


class MinecraftService:
    def __init__(self, app: Any):
        self.app = app
        self.paths: Paths = app.paths
        self.manifest_file = self.paths.versions / "version_manifest_v2.json"
        self._lock = threading.RLock()
        self._manifest: dict | None = None
        self._manifest_time = 0.0
        self._meta_cache: dict[str, dict] = {}

    # ------------------------------------------------------------ manifest
    def manifest(self, force: bool = False) -> dict:
        with self._lock:
            if (
                not force
                and self._manifest
                and time.time() - self._manifest_time < MANIFEST_TTL
            ):
                return self._manifest
            if not force:
                cached = read_json(self.manifest_file, None)
                if isinstance(cached, dict) and cached.get("fetched_at"):
                    if time.time() - float(cached["fetched_at"]) < MANIFEST_TTL:
                        data = cached.get("data") or {}
                        if data.get("versions"):
                            self._manifest = data
                            self._manifest_time = float(cached["fetched_at"])
                            return data
            data = self.app.http.get_json(MANIFEST_URL)
            if not data.get("versions"):
                raise RuntimeError("Mojang вернул пустой список версий")
            write_json(self.manifest_file, {"fetched_at": time.time(), "data": data})
            self._manifest = data
            self._manifest_time = time.time()
            return data

    def list_versions(self, include_snapshots: bool = False) -> list[dict]:
        versions = self.manifest().get("versions", [])
        if not include_snapshots:
            versions = [v for v in versions if v.get("type") == "release"]
        return [
            {"id": v.get("id"), "type": v.get("type"), "releaseTime": v.get("releaseTime")}
            for v in versions
        ]

    def version_entry(self, version_id: str) -> dict:
        version_id = str(version_id)
        for item in self.manifest().get("versions", []):
            if item.get("id") == version_id:
                return item
        raise ValueError(f"Версия {version_id} не найдена в манифесте Mojang")

    def version_meta(self, version_id: str) -> dict:
        version_id = validate_id(version_id, "версия Minecraft")
        if version_id in self._meta_cache:
            return self._meta_cache[version_id]
        target = self.version_dir_file(version_id)
        cached = read_json(target, None)
        if isinstance(cached, dict) and (
            cached.get("libraries") or cached.get("downloads") or cached.get("mainClass")
        ):
            cached.setdefault("id", version_id)
            self._meta_cache[version_id] = cached
            return cached
        entry = self.version_entry(version_id)
        data = self.app.http.get_json(entry["url"])
        write_json(target, data)
        self._meta_cache[version_id] = data
        return data

    def version_dir_file(self, version_id: str) -> Path:
        directory = self.paths.version_dir(version_id)
        return directory / f"{version_id}.json"

    def patched_client_jar(self, version_id: str, meta: dict | None = None) -> Path | None:
        """Патченный клиент Forge 1.17+ для classpath.

        Vanilla ``client.jar`` на classpath превращается в автоматический модуль
        и конфликтует с модулем ``minecraft`` из BootstrapLauncher. Поэтому
        используем jar, собранный установщиком Forge. Для NeoForge клиентский
        jar, наоборот, дублирует модуль ``neoforge``, поэтому его не добавляем.
        """
        main_class = str((meta or {}).get("mainClass") or "")
        if main_class != BOOTSTRAP_MAIN:
            return None
        match = re.match(r"^(?P<mc>.+?)-forge-(?P<loader>.+)$", version_id)
        if not match:
            return None
        full = f"{match.group('mc')}-{match.group('loader')}"
        target = (
            self.paths.libraries / "net" / "minecraftforge" / "forge"
            / full / f"forge-{full}-client.jar"
        )
        return target if target.is_file() else None

    # ------------------------------------------------------------ resolving
    def resolve(self, version_id: str, features: dict[str, bool] | None = None) -> ResolvedVersion:
        features = features or {}
        meta = self.version_meta(version_id)
        parent_meta = None
        if meta.get("inheritsFrom"):
            parent_meta = self.version_meta(meta["inheritsFrom"])

        base = parent_meta or meta
        merged = dict(base)
        merged["id"] = meta.get("id", version_id)
        merged["mainClass"] = meta.get("mainClass") or base.get("mainClass")
        merged["downloads"] = {**(base.get("downloads") or {}), **(meta.get("downloads") or {})}
        merged["assetIndex"] = meta.get("assetIndex") or base.get("assetIndex")
        merged["assets"] = meta.get("assets") or base.get("assets")
        merged["javaVersion"] = meta.get("javaVersion") or base.get("javaVersion")
        merged["type"] = meta.get("type") or base.get("type")
        merged["inheritsFrom"] = meta.get("inheritsFrom")

        # аргументы: родитель + переопределения загрузчика. Для vanilla
        # parent_meta отсутствует, поэтому meta нельзя складывать саму с собой.
        parent_args = (parent_meta or {}).get("arguments") or {}
        meta_args = meta.get("arguments") or {}
        if parent_args or meta_args:
            merged["arguments"] = {
                "game": list(parent_args.get("game") or [])
                + list(meta_args.get("game") or []),
                "jvm": list(parent_args.get("jvm") or [])
                + list(meta_args.get("jvm") or []),
            }
        merged["minecraftArguments"] = meta.get("minecraftArguments") or base.get("minecraftArguments") or ""

        libraries: dict[str, Library] = {}
        for source in ((base, meta) if parent_meta else (meta,)):
            for lib in source.get("libraries") or []:
                if not rules_allow(lib.get("rules"), features):
                    continue
                name = lib.get("name", "")
                downloads = lib.get("downloads") or {}
                artifact = downloads.get("artifact")
                if artifact:
                    library = _library_from_download(name, artifact, self.paths)
                    if library:
                        libraries[library_key(name)] = library
                elif downloads:
                    # Есть только classifiers (например, *-platform у старых
                    # версий): базового jar не существует, 404 не нужен.
                    pass
                elif name:
                    rel = maven_path(name)
                    base_url = (lib.get("url") or LIBRARIES_URL).rstrip("/")
                    libraries[library_key(name)] = Library(
                        name=name,
                        path=self.paths.ensure(self.paths.libraries.joinpath(*rel.split("/"))),
                        url=f"{base_url}/{rel}",
                        sha1=lib.get("sha1"),
                        size=lib.get("size"),
                    )
                # Natives для LWJGL 2 лежат в classifiers и нужны только для
                # распаковки; в classpath их добавлять нельзя.
                natives = lib.get("natives") or {}
                classifier = natives.get(rule_os_key())
                if name and classifier:
                    classifier = classifier.replace(
                        "${arch}", "64" if os_arch() in ("x86_64", "arm64") else "32"
                    )
                    info = (downloads.get("classifiers") or {}).get(classifier)
                    if info:
                        native_name = f"{name}:{classifier}"
                        native_lib = _library_from_download(native_name, info, self.paths)
                        if native_lib:
                            native_lib.is_native = True
                            libraries[library_key(native_name)] = native_lib

        client = (merged.get("downloads") or {}).get("client") or {}
        client_jar = None
        if client.get("url"):
            owner_id = str(meta.get("id") if (meta.get("downloads") or {}).get("client")
                           else (meta.get("inheritsFrom") or merged["id"]))
            client_jar = self.paths.version_dir(owner_id) / "client.jar"

        asset_index = merged.get("assetIndex") or {}
        java_major = int((merged.get("javaVersion") or {}).get("majorVersion") or 8)
        main_class = str(merged.get("mainClass") or "")
        launch_jar = (
            self.patched_client_jar(str(merged["id"]), meta)
            if main_class == BOOTSTRAP_MAIN
            else client_jar
        )
        # Legacy Forge (до 1.5.2): патченный клиент лежит в папке версии,
        # а не в родительской.
        custom_jar = meta.get("mllLaunchJar")
        if custom_jar:
            launch_jar = self.paths.version_dir(str(merged["id"])) / str(custom_jar)

        return ResolvedVersion(
            id=str(merged["id"]),
            kind=str(merged.get("type") or "release"),
            main_class=main_class,
            libraries=list(libraries.values()),
            minecraft_arguments=str(merged.get("minecraftArguments") or ""),
            arguments=merged.get("arguments") or {},
            asset_index_id=str(asset_index.get("id") or merged.get("assets") or ""),
            asset_index_url=str(asset_index.get("url") or ""),
            asset_index_sha1=str(asset_index.get("sha1") or ""),
            assets_root=self.paths.assets,
            client_jar=client_jar,
            launch_jar=launch_jar,
            java_major=java_major,
            natives_dir=self.paths.version_dir(str(merged["id"])) / "natives",
            inherits_from=meta.get("inheritsFrom"),
            legacy_forge=bool(meta.get("mllLegacyForge")),
            fml_libs=[str(name) for name in (meta.get("mllFmlLibs") or [])],
            raw={"client": client, "assetIndex": asset_index},
        )

    # ------------------------------------------------------------- ensure
    def ensure_version(
        self, version_id: str, task: Any = None, features: dict[str, bool] | None = None
    ) -> dict:
        """Скачивает всё нужное для vanilla-версии. Возвращает сводку."""
        resolved = self.resolve(version_id, features)
        concurrency = int(self.app.config.get("downloads", {}).get("concurrency", 8) or 8)
        guard = task.check_cancelled if task else None

        def stage(percent: float, text: str, detail: str = "") -> None:
            if task:
                task.progress(percent, stage=text, detail=detail)

        stage(2, "version.manifest")
        # 1. client jar
        client = resolved.raw.get("client") or {}
        if resolved.client_jar and client.get("url"):
            stage(6, "version.client", resolved.client_jar.name)
            self.app.http.download(
                client["url"], resolved.client_jar,
                sha1=client.get("sha1"), size=client.get("size"), guard=guard,
            )

        # 2. libraries
        stage(10, "version.libraries")
        missing = [
            {
                "url": lib.url,
                "dest": str(lib.path),
                "sha1": lib.sha1,
                "size": lib.size,
            }
            for lib in resolved.libraries
            if lib.url and not verify_file(lib.path, lib.sha1, lib.size)
        ]

        def lib_progress(done: int, total: int) -> None:
            if total:
                stage(10 + 30 * done / total, "version.libraries", f"{done}/{total}")

        if missing:
            self.app.http.download_many(
                missing, concurrency=concurrency, progress=lib_progress, guard=guard
            )

        # 3. natives для старых версий
        stage(42, "version.natives")
        self._extract_natives(resolved, task)

        # 4. assets index
        stage(46, "version.assets_index")
        index = self._ensure_asset_index(resolved, guard)
        objects = index.get("objects") or {}

        # 5. objects
        stage(50, "version.assets")
        items = []
        seen: set[str] = set()
        for entry in objects.values():
            h = entry.get("hash")
            if not h or h in seen:
                continue
            seen.add(h)
            dest = self.paths.asset_objects / h[:2] / h
            if not verify_file(dest, h, entry.get("size")):
                items.append({
                    "url": f"{RESOURCES_URL}/{h[:2]}/{h}",
                    "dest": str(dest),
                    "sha1": h,
                    "size": entry.get("size"),
                })

        def asset_progress(done: int, total: int) -> None:
            if total:
                stage(50 + 46 * done / total, "version.assets", f"{done}/{total}")

        if items:
            self.app.http.download_many(
                items, concurrency=concurrency, progress=asset_progress, guard=guard
            )

        # 6. legacy virtual assets
        self._ensure_virtual_assets(resolved, index)

        stage(100, "version.done")
        return resolved.to_dict(self.paths)

    # -------------------------------------------------------------- assets
    def _ensure_asset_index(self, resolved: ResolvedVersion, guard: Any = None) -> dict:
        index_id = resolved.asset_index_id or "legacy"
        target = self.paths.asset_indexes / f"{validate_id(index_id, 'asset index')}.json"
        cached = read_json(target, None)
        if isinstance(cached, dict) and cached.get("objects"):
            return cached
        if resolved.asset_index_url:
            self.app.http.download(
                resolved.asset_index_url, target,
                sha1=resolved.asset_index_sha1 or None, guard=guard,
            )
        data = read_json(target, None)
        if not isinstance(data, dict):
            # у очень старых версий индекса может не быть — работаем без него
            return {"objects": {}, "virtual": False}
        return data

    def _ensure_virtual_assets(self, resolved: ResolvedVersion, index: dict) -> None:
        virtual = bool(index.get("virtual") or index.get("map_to_resources"))
        if not virtual:
            return
        target_dir = self.paths.assets / "virtual" / (resolved.asset_index_id or "legacy")
        for name, entry in (index.get("objects") or {}).items():
            source = self.paths.asset_objects / entry["hash"][:2] / entry["hash"]
            dest = target_dir.joinpath(*name.split("/"))
            if dest.exists() and dest.stat().st_size == source.stat().st_size:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, dest)
            except OSError:
                dest.write_bytes(source.read_bytes())

    # ------------------------------------------------------------- natives
    def _extract_natives(self, resolved: ResolvedVersion, task: Any = None) -> None:
        if not resolved.natives_dir:
            return
        import zipfile

        meta = self.version_meta(resolved.id)
        parent = self.version_meta(resolved.inherits_from) if resolved.inherits_from else {}
        extracted = 0
        for source in (parent, meta):
            for lib in source.get("libraries") or []:
                if not rules_allow(lib.get("rules")):
                    continue
                natives = lib.get("natives")
                if not natives:
                    continue
                classifier = natives.get(rule_os_key())
                if not classifier:
                    continue
                classifier = classifier.replace("${arch}", "64" if os_arch() in ("x86_64", "arm64") else "32")
                downloads = lib.get("downloads") or {}
                artifact = (downloads.get("classifiers") or {}).get(classifier)
                if not artifact:
                    continue
                jar = self.paths.libraries.joinpath(*(artifact.get("path") or maven_path(f"{lib['name']}:{classifier}")).split("/"))
                if not jar.is_file():
                    continue
                resolved.natives_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(jar) as zf:
                    for info in zf.infolist():
                        if info.is_dir() or info.filename.startswith("META-INF"):
                            continue
                        name = Path(info.filename).name
                        if not name:
                            continue
                        out = resolved.natives_dir / name
                        if out.exists() and out.stat().st_size == info.file_size:
                            continue
                        with zf.open(info) as src, open(out, "wb") as dst:
                            dst.write(src.read())
                        extracted += 1
        if extracted and task:
            task.log(f"Распаковано natives: {extracted}")

    # ------------------------------------------------------------- helpers
    def installed(self) -> list[dict]:
        result = []
        if not self.paths.versions.is_dir():
            return result
        for entry in sorted(self.paths.versions.iterdir()):
            if not entry.is_dir():
                continue
            json_file = entry / f"{entry.name}.json"
            data = read_json(json_file, None)
            if isinstance(data, dict):
                result.append({
                    "id": entry.name,
                    "type": data.get("type", "release"),
                    "inheritsFrom": data.get("inheritsFrom"),
                    "has_client": (entry / "client.jar").is_file(),
                })
        return result

    def installed_ids(self) -> set[str]:
        return {item["id"] for item in self.installed()}

    def download_libraries(self, libraries: list[Library], task: Any = None) -> None:
        items = [
            {"url": lib.url, "dest": str(lib.path), "sha1": lib.sha1, "size": lib.size}
            for lib in libraries
            if lib.url and not verify_file(lib.path, lib.sha1, lib.size)
        ]
        if not items:
            return
        concurrency = int(self.app.config.get("downloads", {}).get("concurrency", 8) or 8)
        done = 0
        total = len(items)

        def progress(count: int, all_count: int) -> None:
            nonlocal done
            done = count
            if task:
                task.progress(100 * count / max(all_count, 1), detail=f"{count}/{all_count}")

        self.app.http.download_many(
            items, concurrency=concurrency, progress=progress,
            guard=task.check_cancelled if task else None,
        )
