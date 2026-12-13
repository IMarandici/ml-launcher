"""Steam-транспорт через e4steam (Steam P2P, App ID 480 / Spacewar).

Своя реализация Steam P2P здесь не нужна: e4steam — готовый мод,
который открывает мир или сервер друзьям через Steam. Задача лаунчера —
поставить совместимый JAR в профиль, проверить Steam и объяснить шаги.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

from .mods import MODRINTH_API
from .tasks import TaskSlice
from .util import now_iso, safe_filename, sha1_file

E4STEAM_MODRINTH = "e4steam"
E4STEAM_CURSEFORGE = "1633302"
FABRIC_API = "fabric-api"
SUPPORTED_LOADERS = {"fabric", "forge", "neoforge", "quilt"}
E4STEAM_RELEASE_API = "https://api.github.com/repos/Kamilhik/e4steam/releases/latest"
COMPATIBILITY_TTL = 10 * 60
# Если GitHub недоступен, используем известные диапазоны последнего релиза.
FALLBACK_RANGES = {
    "fabric": (("1.17", "1.21.11"), ("26.1", "26.4")),
    "quilt": (("1.17", "1.21.11"), ("26.1", "26.4")),
    "forge": (("1.17.1", "1.20.2"),),
    "neoforge": (("1.20.2", "26.3"),),
}


class SteamError(RuntimeError):
    pass


class SteamService:
    def __init__(self, app: Any):
        self.app = app
        self._release_at = 0.0
        self._release_assets: list[dict[str, Any]] | None = None
        self._release_tag = ""

    # ------------------------------------------------------------- compatible
    @staticmethod
    def _version_tuple(value: str) -> tuple[int, int, int] | None:
        text = str(value or "").strip()
        if not re.match(r"^\d+(?:\.\d+)*$", text):
            return None
        parts = [int(item) for item in text.split(".")[:3]]
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts)  # type: ignore[return-value]

    @classmethod
    def _asset_range(cls, name: str) -> tuple[set[str], str, str] | None:
        match = re.match(r"^e4steam-(?P<loader>.+?)-mc(?P<range>\d[\d.\-]*?)-v\d", name)
        if not match:
            return None
        loaders = set(match.group("loader").split("-"))
        raw_range = match.group("range")
        if "-" in raw_range:
            low, high = raw_range.split("-", 1)
        else:
            low = high = raw_range
        if cls._version_tuple(low) is None or cls._version_tuple(high) is None:
            return None
        return loaders, low, high

    def _e4steam_release(self) -> tuple[list[dict[str, Any]] | None, str]:
        now = time.time()
        if now - self._release_at < COMPATIBILITY_TTL:
            return self._release_assets, self._release_tag
        try:
            data = self.app.http.get_json(
                E4STEAM_RELEASE_API,
                headers={"Accept": "application/vnd.github+json"},
                timeout=8,
            )
            assets = [
                item for item in (data or {}).get("assets") or []
                if isinstance(item, dict) and item.get("name")
            ]
            self._release_assets = assets
            self._release_tag = str((data or {}).get("tag_name") or "")
            self._release_at = now
            return self._release_assets, self._release_tag
        except Exception:  # noqa: BLE001
            # Не кэшируем ошибку надолго: следующий запрос попробует снова.
            self._release_at = now - COMPATIBILITY_TTL + 60
            return None, ""

    def compatibility_for(self, mc_version: str, loader: str) -> dict[str, Any]:
        loader = str(loader or "vanilla").lower()
        mc_text = str(mc_version or "").strip()
        mc = self._version_tuple(mc_text)
        if loader not in SUPPORTED_LOADERS:
            return {
                "available": False, "reason": "loader", "asset": None,
                "tag": "", "mc": mc_text, "loader": loader,
            }
        if mc is None:
            return {
                "available": False, "reason": "unknown", "asset": None,
                "tag": "", "mc": mc_text, "loader": loader,
            }
        assets, tag = self._e4steam_release()
        if assets is not None:
            for asset in assets:
                parsed = self._asset_range(str(asset.get("name") or ""))
                if not parsed:
                    continue
                loaders, low, high = parsed
                if loader not in loaders:
                    continue
                low_v = self._version_tuple(low)
                high_v = self._version_tuple(high)
                if low_v is not None and high_v is not None and low_v <= mc <= high_v:
                    return {
                        "available": True, "reason": "", "asset": asset,
                        "tag": tag, "mc": mc_text, "loader": loader,
                    }
            return {
                "available": False, "reason": "no_version", "asset": None,
                "tag": tag, "mc": mc_text, "loader": loader,
            }
        for low, high in FALLBACK_RANGES.get(loader, ()):  # типа GitHub недоступен
            low_v = self._version_tuple(low)
            high_v = self._version_tuple(high)
            if low_v is not None and high_v is not None and low_v <= mc <= high_v:
                return {
                    "available": True, "reason": "fallback", "asset": None,
                    "tag": "", "mc": mc_text, "loader": loader,
                }
        return {
            "available": False, "reason": "no_version", "asset": None,
            "tag": "", "mc": mc_text, "loader": loader,
        }

    def compatibility(self, profile: dict[str, Any]) -> dict[str, Any]:
        return self.compatibility_for(
            str(profile.get("mc_version") or ""),
            str(profile.get("loader") or "vanilla"),
        )

    # ------------------------------------------------------------------ steam
    def status(self) -> dict[str, Any]:
        path = self._steam_path()
        return {
            "running": self._is_running(),
            "path": str(path or ""),
            "platform": sys.platform,
            "supported": sys.platform.startswith("win"),
            "primary": "windows",
        }

    def launch(self) -> dict[str, Any]:
        if not self._is_running():
            path = self._steam_path()
            try:
                if path and Path(path).is_file():
                    subprocess.Popen([str(path)])
                else:
                    webbrowser.open("steam://open/main")
            except OSError as exc:
                raise SteamError(f"Не удалось запустить Steam: {exc}") from exc
        return {"launched": True, "steam": self.status()}

    def _is_running(self) -> bool:
        if sys.platform.startswith("win"):
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                result = subprocess.run(
                    ["tasklist", "/FI", "IMAGENAME eq steam.exe", "/NH"],
                    capture_output=True, text=True, timeout=6, creationflags=creation,
                )
                return "steam.exe" in (result.stdout or "").lower()
            except (OSError, subprocess.SubprocessError):
                return False
        command = ["pgrep", "-x", "Steam"] if sys.platform == "darwin" else ["pgrep", "-x", "steam"]
        try:
            return subprocess.run(
                command, capture_output=True, timeout=5
            ).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _steam_path(self) -> Path | None:
        if sys.platform.startswith("win"):
            try:
                import winreg

                candidates = [
                    (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
                ]
                for root, key_name, value_name in candidates:
                    try:
                        with winreg.OpenKey(root, key_name) as key:
                            value = winreg.QueryValueEx(key, value_name)[0]
                        exe = Path(str(value)) / "steam.exe"
                        if exe.is_file():
                            return exe
                    except OSError:
                        continue
            except ImportError:
                pass
            for base in (Path(r"C:\Program Files (x86)"), Path(r"C:\Program Files")):
                exe = base / "Steam" / "steam.exe"
                if exe.is_file():
                    return exe
            return None
        candidates = [
            Path("/usr/bin/steam"),
            Path.home() / ".steam" / "steam" / "steam.sh",
            Path("/Applications/Steam.app"),
        ]
        return next((item for item in candidates if item.exists()), None)

    # ---------------------------------------------------------------- profile
    def profile_status(self, profile_id: str) -> dict[str, Any]:
        profile = self.app.profiles.get(profile_id)
        loader = str(profile.get("loader") or "vanilla").lower()
        entries = [item for item in profile.get("mods") or [] if isinstance(item, dict)]
        e4steam = self._has_mod(entries, ("e4steam", E4STEAM_CURSEFORGE))
        fabric_api = self._has_mod(entries, (FABRIC_API,))
        requires_fabric = loader in ("fabric", "quilt")
        compatibility = self.compatibility(profile)
        compatible = bool(compatibility.get("available"))
        asset = compatibility.get("asset") if isinstance(compatibility.get("asset"), dict) else {}
        return {
            "profile": {
                "id": profile.get("id"),
                "name": profile.get("name"),
                "mc_version": profile.get("mc_version"),
                "loader": loader,
                "loader_version": profile.get("loader_version"),
            },
            "steam": self.status(),
            "e4steam": e4steam,
            "fabric_api": fabric_api,
            "requires_fabric_api": requires_fabric,
            "loader_supported": loader in SUPPORTED_LOADERS,
            "e4steam_compatible": compatible,
            "compatibility_reason": str(compatibility.get("reason") or ""),
            "e4steam_asset": str(asset.get("name") or ""),
            "e4steam_release": str(compatibility.get("tag") or ""),
            "profile_ready": bool(self.app.profiles.is_ready(profile)),
            "ready": bool(compatible and e4steam and (not requires_fabric or fabric_api)),
        }

    @staticmethod
    def _has_mod(entries: list[dict], projects: tuple[str, ...]) -> bool:
        wanted = {item.lower() for item in projects}
        for item in entries:
            if str(item.get("project_id") or "").lower() in wanted:
                return True
            name = str(item.get("filename") or item.get("file") or "").lower()
            if any(project in name for project in wanted):
                return True
        return False

    def prepare(self, profile_id: str, task: Any) -> dict[str, Any]:
        profile = self.app.profiles.get(profile_id)
        loader = str(profile.get("loader") or "vanilla").lower()
        if loader not in SUPPORTED_LOADERS:
            raise SteamError(
                "e4steam работает только с Fabric, Forge, NeoForge или Quilt. "
                "Создайте профиль с загрузчиком."
            )
        compatibility = self.compatibility(profile)
        if not compatibility.get("available"):
            mc = str(profile.get("mc_version") or "")
            raise SteamError(
                f"Для Minecraft {mc} с загрузчиком {loader} нет версии e4steam"
            )
        task.progress(1, stage="steam.check", detail=profile.get("name") or "")
        entries = [item for item in profile.get("mods") or [] if isinstance(item, dict)]
        installed = []
        if not self._has_mod(entries, ("e4steam", E4STEAM_CURSEFORGE)):
            task.progress(4, stage="steam.install", detail="e4steam")
            installed.append(self._install_e4steam(
                profile_id,
                TaskSlice(task, 4, 70),
                asset=compatibility.get("asset") if isinstance(compatibility.get("asset"), dict) else None,
                release_tag=str(compatibility.get("tag") or ""),
            ))
        if loader in ("fabric", "quilt") and not self._has_mod(entries, (FABRIC_API,)):
            task.progress(72, stage="steam.fabric", detail="Fabric API")
            installed.append(self._install_fabric_api(
                profile, TaskSlice(task, 72, 98)
            ))
        task.progress(100, stage="steam.done", detail=profile.get("name") or "")
        status = self.profile_status(profile_id)
        return {
            "profile_id": profile_id,
            "profile_name": profile.get("name"),
            "installed": [
                {"name": item.get("name"), "file": item.get("file")}
                for item in installed if isinstance(item, dict)
            ],
            "e4steam": status["e4steam"],
            "fabric_api": status["fabric_api"],
            "ready": status["ready"],
        }

    def _install_e4steam(self, profile_id: str, task: Any, *,
                         asset: dict | None = None,
                         release_tag: str = "") -> dict:
        errors: list[str] = []
        try:
            return self.app.mods.install(
                profile_id, "modrinth", E4STEAM_MODRINTH, kind="mod", task=task
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Modrinth: {exc}")
        key = str(self.app.config.get("curseforge_api_key") or "").strip()
        if key:
            try:
                return self.app.mods.install(
                    profile_id, "curseforge", E4STEAM_CURSEFORGE,
                    kind="mod", task=task,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"CurseForge: {exc}")
        if asset:
            try:
                return self._install_asset(profile_id, asset, release_tag, task)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"GitHub: {exc}")
        raise SteamError("Не удалось установить e4steam: " + "; ".join(errors))

    def _install_asset(self, profile_id: str, asset: dict, release_tag: str,
                       task: Any) -> dict:
        url = str(asset.get("browser_download_url") or "")
        if not url:
            raise SteamError("У релиза e4steam нет ссылки на файл")
        filename = safe_filename(str(asset.get("name") or "e4steam.jar"), "e4steam.jar")
        if not filename.lower().endswith(".jar"):
            filename += ".jar"
        dest = self.app.paths.profile_dir(profile_id) / "mods" / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        size = int(asset.get("size") or 0) or None
        self.app.http.download(
            url, dest, size=size,
            guard=getattr(task, "check_cancelled", None),
        )
        entry = {
            "provider": "github",
            "project_id": "e4steam",
            "version_id": release_tag or "github",
            "name": "e4steam",
            "filename": filename,
            "file": self.app.paths.relative(dest),
            "folder": "mods",
            "kind": "mod",
            "sha1": sha1_file(dest),
            "installed_at": now_iso(),
        }
        self.app.mods._record(self.app.profiles.get(profile_id), entry)
        return entry

    def _install_fabric_api(self, profile: dict, task: Any) -> dict:
        profile_id = profile["id"]
        try:
            return self.app.mods.install(
                profile_id, "modrinth", FABRIC_API, kind="mod", task=task
            )
        except Exception as first:  # noqa: BLE001
            # Fabric API помечен как fabric, а Quilt Loader его совместим.
            # Для Quilt ставим точную версию по номеру MC без фильтра загрузчика.
            if str(profile.get("loader") or "").lower() != "quilt":
                raise SteamError(f"Не удалось установить Fabric API: {first}") from first
            mc = str(profile.get("mc_version") or "")
            url = (
                f"{MODRINTH_API}/project/{FABRIC_API}/version?"
                + urllib.parse.urlencode({
                    "game_versions": json.dumps([mc]),
                    "loaders": json.dumps(["fabric"]),
                })
            )
            versions = self.app.http.get_json(url) or []
            if not versions:
                raise SteamError("Для Quilt не найдена версия Fabric API") from first
            return self.app.mods.install(
                profile_id, "modrinth", FABRIC_API,
                version_id=str(versions[0].get("id") or ""),
                kind="mod", task=task,
            )
