"""Портативные сборки Java в ROOT_DIR/runtimes.

Сначала берём официальный runtime Mojang (он зеркалируется Millida и BMCLAPI и
не зависит от GitHub), затем — Adoptium/Temurin как резервный вариант.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tarfile
import threading
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

API = "https://api.adoptium.net/v3/assets/latest/{major}/hotspot"
MOJANG_RUNTIME_URL = (
    "https://launchermeta.mojang.com/v1/products/java-runtime/"
    "2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json"
)

JAVA_NAMES = ("javaw.exe", "java.exe") if sys.platform.startswith("win") else ("java",)

# Какие runtime Mojang обычно соответствуют основным версиям Java.
MOJANG_COMPONENTS = {
    8: ("jre-legacy",),
    16: ("java-runtime-alpha",),
    17: ("java-runtime-gamma", "java-runtime-beta"),
    21: ("java-runtime-delta",),
    25: ("java-runtime-epsilon",),
}


def platform_params() -> tuple[str, str]:
    if sys.platform.startswith("win"):
        ose = "windows"
    elif sys.platform == "darwin":
        ose = "mac"
    else:
        ose = "linux"
    machine = os.uname().machine.lower() if hasattr(os, "uname") else os.environ.get("PROCESSOR_ARCHITECTURE", "").lower()
    arch = "aarch64" if ("arm64" in machine or "aarch64" in machine) else "x64"
    return ose, arch


def mojang_platform_key() -> str:
    ose, arch = platform_params()
    if ose == "windows":
        return "windows-x64"
    if ose == "mac":
        return "mac-os-arm64" if arch == "aarch64" else "mac-os"
    return "linux"


def select_mojang_component(
    components: dict[str, Any], major: int
) -> tuple[str, dict] | None:
    """Выбирает компонент runtime Mojang под нужную версию Java."""
    major = int(major or 8)
    for name in MOJANG_COMPONENTS.get(major, ()):
        entries = components.get(name)
        if isinstance(entries, list) and entries and isinstance(entries[0], dict):
            return name, entries[0]
    for name, entries in components.items():
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            continue
        version_name = str((entries[0].get("version") or {}).get("name") or "")
        match = re.match(r"(\d+)", version_name)
        if match and int(match.group(1)) == major:
            return name, entries[0]
    return None


def safe_relative_path(relative: str) -> Path | None:
    text = str(relative or "").replace("\\", "/")
    path = PurePosixPath(text)
    if not path.parts or path.is_absolute() or ":" in path.parts[0]:
        return None
    if any(part in ("", ".", "..") for part in path.parts):
        return None
    return Path(*path.parts)


class JavaService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths
        self._locks: dict[int, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock_for(self, major: int) -> threading.Lock:
        with self._guard:
            if major not in self._locks:
                self._locks[major] = threading.Lock()
            return self._locks[major]

    # ------------------------------------------------------------ detection
    def find_executable(self, directory: Path) -> Path | None:
        candidates = [
            directory / "bin" / name for name in JAVA_NAMES
        ] + [
            directory / name for name in JAVA_NAMES
        ]
        # Adoptium распаковывает в jdk-21.x.x+x/, Mojang — в bin/ и т.п.
        if directory.is_dir():
            for child in directory.iterdir():
                if child.is_dir():
                    candidates.extend(child / "bin" / name for name in JAVA_NAMES)
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        for found in directory.rglob("java.exe" if sys.platform.startswith("win") else "java"):
            if found.is_file():
                return found
        return None

    def installed(self) -> list[dict]:
        result = []
        if not self.paths.runtimes.is_dir():
            return result
        for entry in sorted(self.paths.runtimes.iterdir()):
            if not entry.is_dir() or not entry.name.startswith("java-"):
                continue
            binary = self.find_executable(entry)
            if binary:
                result.append({"name": entry.name, "path": self.paths.relative(binary)})
        return result

    def manual_java(self) -> Path | None:
        configured = str(self.app.config.get("java_path", "") or "").strip()
        if not configured:
            return None
        try:
            path = self.paths.ensure(configured)
        except ValueError:
            return None
        return path if path.is_file() else None

    # ------------------------------------------------------------- install
    def ensure_java(self, major: int, task: Any = None) -> Path:
        manual = self.manual_java()
        if manual:
            return manual

        major = int(major or 8)
        with self._lock_for(major):
            prefix = f"java-{major}"
            for entry in self.paths.runtimes.iterdir() if self.paths.runtimes.is_dir() else []:
                if entry.is_dir() and (entry.name == prefix or entry.name.startswith(prefix + "-")):
                    binary = self.find_executable(entry)
                    if binary:
                        return binary

            errors: list[str] = []
            try:
                return self._ensure_mojang_runtime(major, task)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Mojang: {exc}")
                if task:
                    task.log(f"Java от Mojang недоступна, пробую Adoptium: {exc}")

            try:
                return self._ensure_adoptium(major, task)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Adoptium: {exc}")
            raise RuntimeError(
                f"Не удалось установить Java {major}: " + "; ".join(errors)
            )

    def _concurrency(self) -> int:
        downloads = self.app.config.get("downloads", {}) or {}
        return max(1, min(int(downloads.get("concurrency", 8) or 8), 16))

    def _ensure_mojang_runtime(self, major: int, task: Any = None) -> Path:
        if task:
            task.progress(3, stage="java.detect", detail=f"Mojang Java {major}")
        data = self.app.http.get_json(MOJANG_RUNTIME_URL)
        platform = mojang_platform_key()
        components = data.get(platform) or {}
        picked = select_mojang_component(components, major)
        if not picked:
            raise RuntimeError(
                f"в каталоге Mojang нет Java {major} для {platform}"
            )
        _name, item = picked
        manifest_url = str(((item.get("manifest") or {}).get("url")) or "")
        if not manifest_url:
            raise RuntimeError("в каталоге Mojang нет ссылки на manifest Java")
        version_name = str((item.get("version") or {}).get("name") or major)
        safe_version = re.sub(r"[^0-9A-Za-z._-]+", "-", version_name).strip("-") or str(major)

        manifest = self.app.http.get_json(manifest_url)
        files = manifest.get("files") or {}
        staging = self.paths.temp / f"java-{major}-mojang-{safe_version}-staging"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        items: list[dict] = []
        links: list[tuple[Path, str]] = []
        executables: list[Path] = []
        try:
            for relative, info in files.items():
                if not isinstance(info, dict):
                    continue
                relative_path = safe_relative_path(relative)
                if relative_path is None:
                    continue
                if info.get("type") == "link":
                    target = str(info.get("target") or "")
                    if target:
                        links.append((relative_path, target))
                    continue
                if info.get("type") != "file":
                    continue
                raw = (info.get("downloads") or {}).get("raw") or {}
                url = raw.get("url")
                if not url:
                    continue
                dest = self.paths.ensure(staging.joinpath(relative_path))
                items.append({
                    "url": url,
                    "dest": str(dest),
                    "sha1": raw.get("sha1"),
                    "size": raw.get("size"),
                })
                if info.get("executable"):
                    executables.append(dest)
            if not items:
                raise RuntimeError("manifest Java не содержит файлов")

            if task:
                task.progress(10, stage="java.download", detail=f"Mojang Java {major}")

            def progress(done: int, total: int) -> None:
                if task and total:
                    task.progress(
                        10 + 60 * done / total,
                        stage="java.download",
                        detail=f"{done}/{total}",
                    )

            self.app.http.download_many(
                items, concurrency=self._concurrency(), progress=progress,
                guard=task.check_cancelled if task else None,
            )

            for relative_path, target in links:
                link = staging.joinpath(relative_path)
                link.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.symlink(target, link)
                except OSError:
                    pass
            if not sys.platform.startswith("win"):
                for binary in executables:
                    try:
                        os.chmod(binary, 0o755)
                    except OSError:
                        pass

            binary = self.find_executable(staging)
            if not binary:
                raise RuntimeError("в архиве Java Mojang не найден исполняемый файл")

            if task:
                task.progress(75, stage="java.extract", detail=f"Java {major}")
            target_dir = self.paths.runtime_dir(f"java-{major}-{safe_version}")
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            shutil.move(str(staging), str(target_dir))
            result = self.find_executable(target_dir)
            if not result:
                raise RuntimeError("Не удалось установить Java Mojang")
            if task:
                task.progress(100, stage="java.done", detail=target_dir.name)
            return result
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def _ensure_adoptium(self, major: int, task: Any = None) -> Path:
        if task:
            task.progress(5, stage="java.detect", detail=f"Java {major}")
        ose, arch = platform_params()
        query = f"?os={ose}&architecture={arch}&image_type=jdk&vendor=eclipse"
        assets = self.app.http.get_json(API.format(major=major) + query)
        if not assets:
            raise RuntimeError(f"Adoptium не предложил Java {major} для {ose}/{arch}")
        package = (assets[0].get("binary") or {}).get("package") or {}
        link = package.get("link")
        if not link:
            raise RuntimeError("В ответе Adoptium нет ссылки на архив Java")
        version = ((assets[0].get("version") or {}).get("semver") or str(major)).replace("+", "-")
        filename = package.get("name") or Path(link).name
        archive = self.paths.temp / f"java-{major}-{version}-{filename}"

        if task:
            task.progress(10, stage="java.download", detail=filename)

        def dl_progress(done: int, total: int) -> None:
            if task and total:
                task.progress(10 + 55 * done / total, stage="java.download",
                              detail=f"{done // (1024 * 1024)} / {max(total // (1024 * 1024), 1)} МБ")

        self.app.http.download(
            link, archive, size=package.get("size"), progress=dl_progress,
            guard=task.check_cancelled if task else None,
        )

        if task:
            task.progress(70, stage="java.extract", detail=filename)
        staging = self.paths.temp / f"java-{major}-{version}-staging"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        if archive.name.lower().endswith(".zip"):
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(staging)
        else:
            with tarfile.open(archive) as tf:
                tf.extractall(staging)
        binary = self.find_executable(staging)
        if not binary:
            raise RuntimeError("В архиве Java не найден исполняемый файл")

        target = self.paths.runtime_dir(f"java-{major}-{version}")
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        shutil.move(str(staging), str(target))
        archive.unlink(missing_ok=True)
        result = self.find_executable(target)
        if not result:
            raise RuntimeError("Не удалось установить Java")
        if task:
            task.progress(100, stage="java.done", detail=target.name)
        return result
