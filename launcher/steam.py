"""Steam-транспорт через e4steam (Steam P2P, App ID 480 / Spacewar).

Своя реализация Steam P2P здесь не нужна: e4steam — готовый мод,
который открывает мир или сервер друзьям через Steam. Задача лаунчера —
поставить совместимый JAR в профиль, проверить Steam и объяснить шаги.
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

from .mods import MODRINTH_API
from .tasks import TaskSlice

E4STEAM_MODRINTH = "e4steam"
E4STEAM_CURSEFORGE = "1633302"
FABRIC_API = "fabric-api"
SUPPORTED_LOADERS = {"fabric", "forge", "neoforge", "quilt"}


class SteamError(RuntimeError):
    pass


class SteamService:
    def __init__(self, app: Any):
        self.app = app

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
            "profile_ready": bool(self.app.profiles.is_ready(profile)),
            "ready": bool(e4steam and (not requires_fabric or fabric_api)),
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
        task.progress(1, stage="steam.check", detail=profile.get("name") or "")
        entries = [item for item in profile.get("mods") or [] if isinstance(item, dict)]
        installed = []
        if not self._has_mod(entries, ("e4steam", E4STEAM_CURSEFORGE)):
            task.progress(4, stage="steam.install", detail="e4steam")
            installed.append(self._install_e4steam(profile_id, TaskSlice(task, 4, 70)))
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

    def _install_e4steam(self, profile_id: str, task: Any) -> dict:
        try:
            return self.app.mods.install(
                profile_id, "modrinth", E4STEAM_MODRINTH, kind="mod", task=task
            )
        except Exception as first:  # noqa: BLE001
            key = str(self.app.config.get("curseforge_api_key") or "").strip()
            if key:
                try:
                    return self.app.mods.install(
                        profile_id, "curseforge", E4STEAM_CURSEFORGE,
                        kind="mod", task=task,
                    )
                except Exception as second:  # noqa: BLE001
                    raise SteamError(
                        f"Не удалось установить e4steam из Modrinth и CurseForge: {second}"
                    ) from second
            raise SteamError(f"Не удалось установить e4steam: {first}") from first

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
