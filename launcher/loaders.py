"""Установка загрузчиков модов: Fabric, Forge, NeoForge."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .minecraft import maven_path
from .net import HttpStatusError, mirror_kind
from .tasks import TaskCancelled
from .util import read_json, write_json

FABRIC_META = "https://meta.fabricmc.net/v2/versions/loader/{mc}"
FABRIC_PROFILE = "https://meta.fabricmc.net/v2/versions/loader/{mc}/{loader}/profile/json"
FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/forge"
FORGE_PROMOS = "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
NEOFORGE_MAVEN = "https://maven.neoforged.net/releases/net/neoforged/neoforge"

LOADERS = ("vanilla", "fabric", "forge", "neoforge")

# Библиотеки, которые FML 1.3–1.4 качал с давно умершего
# files.minecraftforge.net/fmllibs. Кладём их сами в lib профиля.
FML_LIBS = (
    (
        "argo-2.25.jar",
        "https://repo1.maven.org/maven2/net/sourceforge/argo/argo/2.25/argo-2.25.jar",
        "bb672829fde76cb163004752b86b0484bd0a7f4b",
    ),
    (
        "guava-12.0.1.jar",
        "https://repo1.maven.org/maven2/com/google/guava/guava/12.0.1/guava-12.0.1.jar",
        "b8e78b9af7bf45900e14c6f958486b6ca682195f",
    ),
    (
        "asm-all-4.0.jar",
        "https://web.archive.org/web/2014id_/http://files.minecraftforge.net/fmllibs/asm-all-4.0.jar",
        "98308890597acb64047f7e896638e0d98753ae82",
    ),
    (
        "bcprov-jdk15on-147.jar",
        "https://repo1.maven.org/maven2/org/bouncycastle/bcprov-jdk15on/1.47/bcprov-jdk15on-1.47.jar",
        "b6f5d9926b0afbde9f4dbe3db88c5247be7794bb",
    ),
)

# FML 1.5.2 (LegacyFixer) просит deobfuscation_data с давно мёртвого
# files.minecraftforge.net/fmllibs. Забираем точную копию из веб-архива.
FML_DEOBF_URL = (
    "https://web.archive.org/web/2014id_/"
    "http://files.minecraftforge.net/fmllibs/{name}"
)
FML_DEOBF_SHA1 = {
    "deobfuscation_data_1.5.2.zip": "446e55cd986582c70fcf12cb27bc00114c5adfd9",
}


def neoforge_mc(version: str) -> str:
    match = re.match(r"^(\d+)\.(\d+)\.", version)
    if not match:
        return ""
    major, minor = match.group(1), match.group(2)
    return f"1.{major}" if minor == "0" else f"1.{major}.{minor}"


def version_kind(version_id: str) -> str:
    lower = version_id.lower()
    if lower.startswith("fabric"):
        return "fabric"
    if lower.startswith("neoforge"):
        return "neoforge"
    if "forge" in lower:
        return "forge"
    return "vanilla"


class LoaderService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths
        self._xml_cache: dict[str, tuple[float, list[str]]] = {}

    # ------------------------------------------------------------- listing
    def _maven_versions(self, url: str, ttl: int = 300) -> list[str]:
        cached = self._xml_cache.get(url)
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
        raw = self.app.http.request("GET", url)
        root = ET.fromstring(raw)
        versions = [node.text for node in root.iter("{http://maven.apache.org/POM/4.0.0}version") if node.text]
        if not versions:
            versions = [node.text for node in root.iter("version") if node.text]
        self._xml_cache[url] = (time.time(), versions)
        return versions

    def forge_versions(self, mc: str) -> list[dict]:
        prefix = f"{mc}-"
        result = []
        for item in self._maven_versions(f"{FORGE_MAVEN}/maven-metadata.xml"):
            if not item.startswith(prefix):
                continue
            rest = item[len(prefix):]
            if any(marker in rest.lower() for marker in ("mapped", "snapshot", "beta", "alpha")):
                continue
            # старые сборки имеют вид 1.7.10-10.13.4.1614-1.7.10
            if rest.endswith(f"-{mc}"):
                rest = rest[: -len(mc) - 1]
            if not re.match(r"^\d[\d.]*$", rest):
                continue
            result.append({"id": rest, "version": rest, "maven": item})
        result.sort(key=lambda entry: self._version_key(entry["version"]), reverse=True)
        return result

    def forge_promotions(self, mc: str) -> dict[str, str]:
        try:
            data = self.app.http.get_json(FORGE_PROMOS)
        except Exception:  # noqa: BLE001
            return {}
        promos = data.get("promos") or {}
        return {
            "latest": promos.get(f"{mc}-latest", ""),
            "recommended": promos.get(f"{mc}-recommended", ""),
        }

    def neoforge_versions(self, mc: str) -> list[dict]:
        result = []
        for item in self._maven_versions(f"{NEOFORGE_MAVEN}/maven-metadata.xml"):
            if not re.match(r"^\d+\.\d+\.\d+", item):
                continue
            if neoforge_mc(item) != mc:
                continue
            result.append({"id": item, "version": item})
        result.sort(key=lambda item: self._version_key(item["version"]), reverse=True)
        return result

    def fabric_versions(self, mc: str) -> list[dict]:
        data = self.app.http.get_json(FABRIC_META.format(mc=mc))
        result = []
        for item in data or []:
            loader = (item or {}).get("loader") or {}
            if not loader.get("version"):
                continue
            result.append({
                "id": loader["version"],
                "version": loader["version"],
                "stable": bool(loader.get("stable")),
            })
        return result

    @staticmethod
    def _version_key(text: str) -> tuple:
        parts = re.split(r"[.\-+]", str(text))
        key = []
        for part in parts:
            key.append((1, int(part)) if part.isdigit() else (0, part))
        return tuple(key)

    def available(self, loader: str, mc: str) -> list[dict]:
        loader = (loader or "vanilla").lower()
        if loader == "vanilla":
            return []
        if loader == "fabric":
            return self.fabric_versions(mc)
        if loader == "forge":
            return self.forge_versions(mc)
        if loader == "neoforge":
            return self.neoforge_versions(mc)
        raise ValueError(f"Неизвестный загрузчик: {loader}")

    # -------------------------------------------------------------- install
    def install(self, mc: str, loader: str, loader_version: str, task: Any) -> dict:
        loader = (loader or "vanilla").lower()
        if loader == "vanilla":
            return {"version_id": mc, "loader": "vanilla", "loader_version": ""}
        if loader == "fabric":
            version_id = self.install_fabric(mc, loader_version, task)
        elif loader == "forge":
            version_id = self.install_forge(mc, loader_version, task)
        elif loader == "neoforge":
            version_id = self.install_neoforge(mc, loader_version, task)
        else:
            raise ValueError(f"Неизвестный загрузчик: {loader}")
        return {"version_id": version_id, "loader": loader, "loader_version": loader_version}

    def install_fabric(self, mc: str, loader_version: str, task: Any) -> str:
        task.progress(5, stage="loader.fabric_profile", detail=loader_version)
        profile = self.app.http.get_json(FABRIC_PROFILE.format(mc=mc, loader=loader_version))
        version_id = str(profile.get("id") or f"fabric-loader-{loader_version}-{mc}")
        directory = self.paths.version_dir(version_id)
        write_json(directory / f"{version_id}.json", profile)
        task.log(f"Fabric профиль: {version_id}")
        task.progress(15, stage="loader.libraries")
        self.app.minecraft.ensure_version(version_id, task)
        return version_id

    # ---------------------------------------------------------------- forge
    def _java_for_install(self, mc: str, task: Any) -> Path:
        try:
            meta = self.app.minecraft.version_meta(mc)
            major = int((meta.get("javaVersion") or {}).get("majorVersion") or 8)
        except Exception:  # noqa: BLE001
            major = 8
        if task:
            task.progress(8, stage="loader.java", detail=f"Java {major}")
        return self.app.java.ensure_java(major, task)

    def _ensure_launcher_profiles(self) -> None:
        target = self.paths.root / "launcher_profiles.json"
        if not target.exists():
            write_json(target, {"profiles": {}, "settings": {}, "version": 3})

    @staticmethod
    def _installer_supports_mirror(jar: Path) -> bool:
        try:
            with zipfile.ZipFile(jar) as archive:
                if "install_profile.json" not in archive.namelist():
                    return False
                profile = json.loads(
                    archive.read("install_profile.json").decode("utf-8")
                )
                return bool(profile.get("mirrorList"))
        except (zipfile.BadZipFile, ValueError, KeyError):
            return False

    def _installer_args(self, jar: Path, java: Path) -> list[str]:
        args = [str(java), "-jar", str(jar), "--installClient", str(self.paths.root)]
        # Современные установщики Forge/NeoForge умеют брать Maven-артефакты
        # с зеркала. Это важно там, где официальные CDN недоступны. Старым
        # установщикам неизвестный --mirror только помешал бы. Прокси-зеркала
        # (Millida) не отдают Maven-раскладку, поэтому для них выбираем первое
        # prefix-зеркало (BMCLAPI); библиотеки к этому моменту уже предзагружены.
        prefixes = [
            base for base in self.app.http.mirror_bases()
            if mirror_kind(base) == "prefix"
        ]
        if (
            self.app.http.source_mode() in ("auto", "mirror")
            and self._installer_supports_mirror(jar)
            and prefixes
        ):
            mirror = prefixes[0].rstrip("/") + "/maven/"
            args.extend(["--mirror", mirror])
        return args

    def _run_installer(self, jar: Path, mc: str, task: Any, log_name: str) -> None:
        java = self._java_for_install(mc, task)
        self._ensure_launcher_profiles()
        self._prepare_installer(jar, mc, task)
        log_path = self.paths.logs / f"install-{log_name}.log"
        creation = 0
        if sys.platform.startswith("win"):
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        task.progress(45, stage="loader.installer", detail=jar.name)
        args = self._installer_args(jar, java)
        with open(log_path, "wb") as log:
            if not task:
                process = subprocess.run(
                    args,
                    cwd=str(self.paths.root),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=creation,
                    timeout=1800,
                )
                returncode = process.returncode
            else:
                # Установщик может идти минутами: следим за отменой и гасим процесс.
                process = subprocess.Popen(
                    args,
                    cwd=str(self.paths.root),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=creation,
                )
                started = time.monotonic()
                returncode = None
                while True:
                    returncode = process.poll()
                    if returncode is not None:
                        break
                    if task.cancelled:
                        self._stop_process(process)
                        raise TaskCancelled()
                    if time.monotonic() - started > 1800:
                        self._stop_process(process)
                        raise RuntimeError("Установщик не завершился за 30 минут")
                    time.sleep(0.25)
        if returncode != 0:
            tail = log_path.read_text("utf-8", "replace")[-1200:]
            raise RuntimeError(f"Установщик завершился с кодом {returncode}:\n{tail}")

    @staticmethod
    def _stop_process(process: subprocess.Popen) -> None:
        try:
            process.terminate()
            process.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            try:
                process.kill()
                process.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError, AttributeError):
                pass

    @staticmethod
    def _safe_artifact_path(value: str) -> Path | None:
        text = str(value or "").replace("\\", "/")
        parts = [part for part in text.split("/") if part not in ("", ".")]
        if not parts or ".." in parts or text.startswith("/") or ":" in parts[0]:
            return None
        return Path(*parts)

    def _installer_libraries(self, jar: Path) -> list[dict]:
        """Собирает библиотеки установщика, чтобы скачать их через зеркало.

        Современные установщики Forge/NeoForge скачивают Maven-артефакты сами.
        NeoForge 1.21+ вообще игнорирует --mirror для библиотек, поэтому
        предзагрузка в libraries/ — единственный способ не ходить на
        официальные CDN. Установщик пропускает файлы с верным SHA1.
        """
        items: list[dict] = []
        seen: set[str] = set()
        try:
            archive = zipfile.ZipFile(jar)
        except zipfile.BadZipFile:
            return items
        with archive:
            names = set(archive.namelist())
            for name in ("install_profile.json", "version.json"):
                if name not in names:
                    continue
                try:
                    data = json.loads(archive.read(name).decode("utf-8"))
                except (ValueError, KeyError):
                    continue
                for library in data.get("libraries") or []:
                    if not isinstance(library, dict):
                        continue
                    artifact = (library.get("downloads") or {}).get("artifact") or {}
                    url = str(artifact.get("url") or "")
                    relative = self._safe_artifact_path(str(artifact.get("path") or ""))
                    if not url or relative is None:
                        continue
                    dest = self.paths.ensure(self.paths.libraries / relative)
                    key = str(dest).casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    items.append({
                        "url": url,
                        "dest": str(dest),
                        "sha1": artifact.get("sha1"),
                        "size": artifact.get("size"),
                    })
        return items

    def _seed_vanilla_jar(self, mc: str) -> None:
        """Кладёт копию клиента туда, где установщик её ищет.

        Установщик Forge/NeoForge ожидает versions/<mc>/<mc>.jar. Если файл
        уже есть, он не запрашивает манифест и client.jar у Mojang — это важно
        при недоступных официальных CDN.
        """
        directory = self.paths.version_dir(mc)
        source = directory / "client.jar"
        target = directory / f"{mc}.jar"
        if not source.is_file():
            return
        try:
            if target.is_file() and target.stat().st_size == source.stat().st_size:
                return
        except OSError:
            return
        try:
            shutil.copy2(source, target)
        except OSError:
            pass

    def _prepare_installer(self, jar: Path, mc: str, task: Any) -> None:
        self._seed_vanilla_jar(mc)
        items = self._installer_libraries(jar)
        if not items:
            return
        if task:
            task.progress(15, stage="loader.libraries", detail=f"{len(items)} файлов")
        concurrency = max(1, min(int(self.app.config.get("downloads", {}).get("concurrency", 8) or 8), 16))

        def progress(done: int, total: int) -> None:
            if task and total:
                task.progress(15 + 25 * done / total, stage="loader.libraries", detail=f"{done}/{total}")

        try:
            self.app.http.download_many(
                items, concurrency=concurrency, progress=progress,
                guard=task.check_cancelled if task else None,
            )
        except TaskCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            # Установщик умеет качать сам (и у Forge есть --mirror), поэтому
            # частичный сбой предзагрузки не должен ломать установку.
            if task:
                task.log(f"Предзагрузка библиотек установщика не завершена: {exc}")

    def install_forge(self, mc: str, loader_version: str, task: Any) -> str:
        entries = []
        try:
            entries = self.forge_versions(mc)
        except Exception:  # noqa: BLE001
            entries = []
        match = next(
            (e for e in entries if e["version"] == loader_version or e["maven"] == loader_version),
            None,
        )
        full = match["maven"] if match else f"{mc}-{loader_version}"
        expected = f"{mc}-forge-{loader_version}"
        if (self.paths.version_dir(expected) / f"{expected}.json").is_file():
            task.log("Forge уже установлен")
            return expected
        jar = self.paths.temp / f"forge-{full}-installer.jar"
        url = f"{FORGE_MAVEN}/{full}/forge-{full}-installer.jar"
        task.progress(3, stage="loader.download", detail=jar.name)
        try:
            self.app.http.download(url, jar, guard=task.check_cancelled)
        except HttpStatusError as exc:
            if exc.status != 404:
                raise
            # У Forge до 1.5.2 установщика нет: только universal/client zip,
            # который нужно влить в клиентский jar вручную.
            task.log("Установщик Forge не найден, используется legacy-архив")
            return self.install_forge_legacy(mc, full, loader_version, task)
        if not self._installer_is_modern(jar):
            task.log("Установщик Forge старого формата, применяется legacy-установка")
            try:
                return self.install_forge_legacy(
                    mc, full, loader_version, task, installer=jar
                )
            finally:
                jar.unlink(missing_ok=True)

        # Сначала кладём в libraries/ ванильные библиотеки через наш HTTP-слой
        # (с зеркалом), иначе установщик сам пойдёт на официальные CDN.
        task.progress(10, stage="loader.vanilla", detail=mc)
        self.app.minecraft.ensure_version(mc, task)
        self._run_installer(jar, mc, task, f"forge-{full}")
        jar.unlink(missing_ok=True)
        task.progress(80, stage="loader.finalize")
        found = self._find_installed_version(mc, "forge")
        if not found:
            raise RuntimeError("Forge установился, но профиль версии не найден в ROOT_DIR/versions")
        self._verify_loader_version(found, task)
        return found

    @staticmethod
    def _installer_is_modern(jar: Path) -> bool:
        """Современный установщик содержит version.json и умеет --installClient."""
        try:
            with zipfile.ZipFile(jar) as archive:
                return "version.json" in archive.namelist()
        except zipfile.BadZipFile:
            return True

    # ------------------------------------------------------- legacy forge
    def install_forge_legacy(
        self,
        mc: str,
        full: str,
        loader_version: str,
        task: Any,
        installer: Path | None = None,
    ) -> str:
        """Forge без современного установщика: патчим копию клиентского jar.

        Для 1.5.2–1.6.4 старый установщик содержит universal jar и
        install_profile.json с готовым versionInfo (mainClass, аргументы,
        библиотеки). Для 1.2.5–1.4.7 в Maven лежит только client/universal zip.
        """
        expected = f"{mc}-forge-{loader_version}"
        directory = self.paths.version_dir(expected)
        if (directory / f"{expected}.json").is_file():
            task.log("Forge уже установлен")
            return expected

        task.progress(10, stage="loader.vanilla", detail=mc)
        self.app.minecraft.ensure_version(mc, task)

        version_info: dict[str, Any] = {}
        archive: Path | None = None
        if installer is not None:
            version_info, archive = self._extract_legacy_installer(installer)

        if archive is None:
            for suffix in ("-universal.zip", "-client.zip"):
                url = f"{FORGE_MAVEN}/{full}/forge-{full}{suffix}"
                candidate = self.paths.temp / f"forge-{full}{suffix}"
                try:
                    self.app.http.download(url, candidate, guard=task.check_cancelled)
                    archive = candidate
                    break
                except HttpStatusError as exc:
                    if exc.status != 404:
                        raise
        if archive is None:
            raise RuntimeError(
                f"Для Forge {full} нет ни установщика, ни universal/client-архива"
            )

        task.progress(60, stage="loader.patch", detail=archive.name)
        parent_dir = self.paths.version_dir(mc)
        source = parent_dir / "client.jar"
        if not source.is_file():
            raise RuntimeError(f"Не найден клиент {mc}: {source}")
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "client.jar"
        with zipfile.ZipFile(archive) as overlay:
            has_fml = "cpw/mods/fml/relauncher/FMLRelauncher.class" in overlay.namelist()
            self._merge_client_jar(source, overlay, target)
        archive.unlink(missing_ok=True)

        fml_libs: list[str] = []
        if has_fml and version_info:
            # 1.5.2: LegacyFixer оставляет только deobfuscation data, остальные
            # библиотеки приходят из versionInfo.
            name = f"deobfuscation_data_{mc}.zip"
            task.progress(70, stage="loader.fml_libs", detail=name)
            libs_dir = directory / "fml-libs"
            try:
                self.app.http.download(
                    FML_DEOBF_URL.format(name=name),
                    libs_dir / name,
                    sha1=FML_DEOBF_SHA1.get(name),
                    guard=task.check_cancelled,
                )
                fml_libs.append(name)
            except HttpStatusError as exc:
                if exc.status != 404:
                    raise
        elif has_fml:
            task.progress(70, stage="loader.fml_libs", detail="FML libraries")
            libs_dir = directory / "fml-libs"
            for name, url, sha1 in FML_LIBS:
                self.app.http.download(url, libs_dir / name, sha1=sha1, guard=task.check_cancelled)
                fml_libs.append(name)

        parent_meta = self.app.minecraft.version_meta(mc)
        arguments = str(
            version_info.get("minecraftArguments")
            or parent_meta.get("minecraftArguments")
            or ""
        )

        data: dict[str, Any] = {
            "id": expected,
            "inheritsFrom": mc,
            "type": "release",
            "mainClass": version_info.get("mainClass") or parent_meta.get("mainClass"),
            "downloads": {"client": {}},
            "libraries": self._legacy_libraries(version_info, parent_meta),
            "mllLaunchJar": "client.jar",
            "mllLegacyForge": True,
        }
        if arguments:
            data["minecraftArguments"] = arguments
        if fml_libs:
            data["mllFmlLibs"] = fml_libs
        write_json(directory / f"{expected}.json", data)
        task.log(f"Forge {full} установлен в {expected} (legacy)")
        return expected

    def _extract_legacy_installer(
        self, installer: Path
    ) -> tuple[dict[str, Any], Path | None]:
        """Достаёт versionInfo и universal jar из старого установщика."""
        try:
            with zipfile.ZipFile(installer) as archive:
                names = archive.namelist()
                if "install_profile.json" not in names:
                    return {}, None
                profile = json.loads(archive.read("install_profile.json").decode("utf-8"))
                version_info = profile.get("versionInfo") or {}
                file_path = str((profile.get("install") or {}).get("filePath") or "")
                if not file_path or file_path not in names:
                    return version_info, None
                target = self.paths.temp / Path(file_path).name
                target.write_bytes(archive.read(file_path))
                return version_info, target
        except (zipfile.BadZipFile, ValueError):
            return {}, None

    @staticmethod
    def _legacy_libraries(
        version_info: dict[str, Any], parent_meta: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Библиотеки старого versionInfo без universal jar и дублей ванили."""
        parent_names = {
            str(lib.get("name"))
            for lib in parent_meta.get("libraries") or []
            if lib.get("name")
        }
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for lib in version_info.get("libraries") or []:
            name = str(lib.get("name") or "")
            if not name or name in seen or name in parent_names:
                continue
            if name.startswith("net.minecraftforge:minecraftforge:"):
                # Этот артефакт — сам universal jar, мы уже влили его в client.jar.
                continue
            if name.startswith("net.minecraftforge:forge:"):
                # То же для установщиков 1.7.10–1.8.9.
                continue
            seen.add(name)
            result.append(lib)
        return result

    def prepare_legacy_libs(self, version_id: str, game_dir: Path) -> None:
        """Копирует FML-библиотеки в <game_dir>/lib перед запуском."""
        meta = read_json(self.paths.version_dir(version_id) / f"{version_id}.json", None)
        names = (meta or {}).get("mllFmlLibs") or []
        if not names:
            return
        source_dir = self.paths.version_dir(version_id) / "fml-libs"
        target_dir = game_dir / "lib"
        for name in names:
            source = source_dir / str(name)
            target = target_dir / str(name)
            if not source.is_file():
                continue
            if target.is_file() and target.stat().st_size == source.stat().st_size:
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    @staticmethod
    def _merge_client_jar(source: Path, overlay: zipfile.ZipFile, target: Path) -> None:
        """Собирает новый jar: ванильные классы + патчи Forge.

        Ванильные подписи Mojang убираем (иначе «signer information does not
        match»), а META-INF самого Forge оставляем — FML проверяет подпись.
        """
        entries: dict[str, bytes] = {}
        with zipfile.ZipFile(source) as base:
            for info in base.infolist():
                if info.is_dir() or info.filename.upper().startswith("META-INF/"):
                    continue
                entries[info.filename] = base.read(info)
        for info in overlay.infolist():
            if info.is_dir():
                continue
            entries[info.filename] = overlay.read(info)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
            for name, payload in entries.items():
                out.writestr(name, payload)

    def install_neoforge(self, mc: str, loader_version: str, task: Any) -> str:
        expected = f"neoforge-{loader_version}"
        if (self.paths.version_dir(expected) / f"{expected}.json").is_file():
            task.log("NeoForge уже установлен")
            return expected
        jar = self.paths.temp / f"neoforge-{loader_version}-installer.jar"
        url = f"{NEOFORGE_MAVEN}/{loader_version}/neoforge-{loader_version}-installer.jar"
        task.progress(3, stage="loader.download", detail=jar.name)
        self.app.http.download(url, jar, guard=task.check_cancelled)
        task.progress(10, stage="loader.vanilla", detail=mc)
        self.app.minecraft.ensure_version(mc, task)
        self._run_installer(jar, mc, task, f"neoforge-{loader_version}")
        jar.unlink(missing_ok=True)
        task.progress(80, stage="loader.finalize")
        found = self._find_installed_version(mc, "neoforge")
        if not found:
            raise RuntimeError("NeoForge установился, но профиль версии не найден в ROOT_DIR/versions")
        return found

    def _find_installed_version(self, mc: str, kind: str) -> str | None:
        candidates = []
        for entry in self.paths.versions.iterdir():
            if not entry.is_dir():
                continue
            data = read_json(entry / f"{entry.name}.json", None)
            if not isinstance(data, dict):
                continue
            if kind == "forge" and "forge" not in entry.name.lower():
                continue
            if kind == "neoforge" and "neoforge" not in entry.name.lower():
                continue
            parent = data.get("inheritsFrom") or ""
            if parent != mc:
                main = data.get("id", "")
                if mc not in main:
                    continue
            candidates.append((entry.stat().st_mtime, entry.name))
        if not candidates:
            return None
        candidates.sort(reverse=True)
        return candidates[0][1]

    def _verify_loader_version(self, version_id: str, task: Any) -> None:
        data = read_json(self.paths.version_dir(version_id) / f"{version_id}.json", None)
        if isinstance(data, dict) and data.get("inheritsFrom"):
            task.log(f"Загрузчик установлен: {version_id} (родитель {data['inheritsFrom']})")
