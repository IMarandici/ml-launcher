"""Сборка команды запуска и старт Minecraft."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import __version__
from .minecraft import BOOTSTRAP_MAIN, ResolvedVersion, rules_allow
from .util import now_iso, read_json

PLACEHOLDER = re.compile(r"\$\{([a-zA-Z0-9_]+)\}")


class LaunchError(RuntimeError):
    pass


def split_args(text: str) -> list[str]:
    """Разбивает строку аргументов, сохраняя обратные слэши Windows-путей."""
    if not text:
        return []
    pattern = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
    result = []
    for match in pattern.finditer(text):
        result.append(match.group(1) if match.group(1) is not None
                      else match.group(2) if match.group(2) is not None
                      else match.group(3))
    return result


def split_server_address(server: str) -> tuple[str, str]:
    """Возвращает host и port из адреса вида host:25565."""
    text = str(server or "").strip()
    if not text:
        return "", ""
    if text.startswith("[") and "]" in text:
        host = text[: text.index("]") + 1]
        rest = text[text.index("]") + 1:]
        return host, (rest[1:] if rest.startswith(":") else "25565")
    if text.count(":") == 1:
        host, port = text.rsplit(":", 1)
        if port.isdigit():
            return host, port
    return text, "25565"


def is_quick_play(mc_version: str) -> bool:
    """В 1.20 (23w14a) старые --server/--port заменены на Quick Play."""
    text = str(mc_version or "").strip()
    match = re.match(r"^(\d+)\.(\d+)", text)
    if match:
        return (int(match.group(1)), int(match.group(2))) >= (1, 20)
    snapshot = re.match(r"^(\d{2})w(\d{2})", text)
    if snapshot:
        return (2000 + int(snapshot.group(1)), int(snapshot.group(2))) >= (2023, 14)
    # Неизвестный формат: современные сборки встречаются чаще.
    return True


def join_arguments(mc_version: str, server: str) -> list[str]:
    if not str(server or "").strip():
        return []
    host, port = split_server_address(server)
    if not host:
        return []
    if is_quick_play(mc_version):
        return ["--quickPlayMultiplayer", f"{host}:{port}"]
    return ["--server", host, "--port", port]


def sanitize_command(args: list[str]) -> str:
    cleaned = []
    for arg in args:
        if len(arg) > 200:
            arg = arg[:120] + "…" + arg[-30:]
        cleaned.append(arg)
    text = " ".join(cleaned)
    return re.sub(r"(accessToken|access_token)([=: ]+)\S+", r"\1\2***", text)


class LaunchService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths
        self._processes: dict[str, subprocess.Popen] = {}

    # --------------------------------------------------------------- public
    def build(
        self,
        profile: dict,
        account: dict,
        *,
        window: tuple[int, int] | None = None,
        server: str | None = None,
    ) -> tuple[list[str], dict[str, Any]]:
        version_id = self.app.profiles.installed_version_id(profile)
        if not version_id:
            raise LaunchError("Версия профиля не установлена")
        resolved = self.app.minecraft.resolve(version_id)
        if not resolved.main_class:
            raise LaunchError("В версии нет mainClass")
        missing = self._missing_files(resolved)
        if missing:
            raise LaunchError(
                "Не хватает файлов версии. Запустите установку профиля. "
                f"Например: {', '.join(missing[:3])}"
            )

        java = self.app.java.ensure_java(resolved.java_major or 8)
        game_dir = self.paths.profile_dir(profile["id"])
        if resolved.legacy_forge and resolved.fml_libs:
            self.app.loaders.prepare_legacy_libs(resolved.id, game_dir)
        for sub in ("mods", "config", "logs", "saves", "resourcepacks", "shaderpacks"):
            (game_dir / sub).mkdir(parents=True, exist_ok=True)
        natives = resolved.natives_dir or (self.paths.version_dir(resolved.id) / "natives")
        natives.mkdir(parents=True, exist_ok=True)

        classpath = self._classpath(resolved)
        memory = self._memory(profile)
        width, height = self._resolution(profile, window)
        features = {"has_custom_resolution": bool(width and height)}

        assets_root = self._assets_root(resolved)
        variables = self._variables(
            resolved=resolved,
            profile=profile,
            account=account,
            game_dir=game_dir,
            natives=natives,
            classpath=classpath,
            assets_root=assets_root,
            width=width,
            height=height,
        )

        jvm_args = self._jvm_arguments(resolved, features, variables, memory)
        game_args = self._game_arguments(resolved, features, variables)
        game_args.extend(join_arguments(profile.get("mc_version") or resolved.id, server or ""))
        command = [str(java), *jvm_args, resolved.main_class, *game_args]
        info = {
            "command": sanitize_command(command),
            "java": str(java),
            "game_dir": str(game_dir),
            "classpath_count": len(classpath.split(os.pathsep)) if classpath else 0,
            "version": resolved.id,
            "server": str(server or ""),
        }
        return command, info

    def launch(self, profile_id: str, account: dict | None = None,
               server: str | None = None) -> dict:
        profile = self.app.profiles.get(profile_id)
        if not self.app.profiles.is_ready(profile):
            raise LaunchError("Профиль не готов к запуску: установите версию")
        account = account or self.app.accounts.active_account()
        account = self.app.accounts.refresh_if_needed(account)

        command, info = self.build(profile, account, server=server)
        game_dir = self.paths.profile_dir(profile_id)
        log_dir = game_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / time.strftime("launcher-%Y%m%d-%H%M%S.log")
        log_file = open(log_path, "wb")
        creation = 0
        if sys.platform.startswith("win"):
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            process = subprocess.Popen(
                command,
                cwd=str(game_dir),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creation,
            )
        except OSError as exc:
            log_file.close()
            raise LaunchError(f"Не удалось запустить Java: {exc}") from exc

        self._processes[profile_id] = process
        self.app.profiles.touch(profile_id)
        started = time.time()

        def waiter() -> None:
            try:
                process.wait()
            finally:
                log_file.close()
                # Сначала сохраняем время игры, потом убираем процесс: иначе
                # интерфейс успеет увидеть «не запущен» со старым временем.
                self.app.profiles.add_play_time(profile_id, int(time.time() - started))
                self._processes.pop(profile_id, None)

        threading.Thread(target=waiter, daemon=True, name=f"wait-{profile_id}").start()
        info.update({
            "pid": process.pid,
            "log": self.paths.relative(log_path),
            "started_at": now_iso(),
            "account": account.get("username"),
            "profile": profile.get("name"),
        })
        return info

    def running(self) -> dict[str, int]:
        return {pid: proc.pid for pid, proc in self._processes.items() if proc.poll() is None}

    def stop(self, profile_id: str) -> bool:
        process = self._processes.get(profile_id)
        if not process or process.poll() is not None:
            return False
        process.terminate()
        return True

    # -------------------------------------------------------------- helpers
    def _missing_files(self, resolved: ResolvedVersion) -> list[str]:
        missing = []
        for lib in resolved.libraries:
            if not lib.path.is_file():
                missing.append(lib.name)
        if resolved.launch_jar and not resolved.launch_jar.is_file():
            missing.append("client.jar")
        elif resolved.client_jar and not resolved.client_jar.is_file():
            missing.append("client.jar")
        return missing

    def _classpath(self, resolved: ResolvedVersion) -> str:
        parts = [str(lib.path) for lib in resolved.libraries if lib.path.is_file() and not lib.is_native]
        game_jar = resolved.launch_jar
        if game_jar is None and resolved.main_class != BOOTSTRAP_MAIN:
            game_jar = resolved.client_jar
        if game_jar and game_jar.is_file():
            parts.append(str(game_jar))
        # natives-джарники (LWJGL 2) в старых версиях добавляются как библиотеки,
        # здесь же достаточно обычных библиотек и клиента.
        return os.pathsep.join(parts)

    def _memory(self, profile: dict) -> dict[str, str]:
        global_mem = self.app.config.get("memory", {}) or {}
        mem = profile.get("memory") or {}
        if mem.get("inherit", True):
            return {
                "xms": global_mem.get("xms") or "2G",
                "xmx": global_mem.get("xmx") or "4G",
                "jvm_args": global_mem.get("jvm_args") or "",
            }
        return {
            "xms": mem.get("xms") or global_mem.get("xms") or "2G",
            "xmx": mem.get("xmx") or global_mem.get("xmx") or "4G",
            "jvm_args": mem.get("jvm_args") or "",
        }

    def _resolution(self, profile: dict, override: tuple[int, int] | None) -> tuple[int, int]:
        if override and all(override):
            return int(override[0]), int(override[1])
        window = profile.get("window") or {}
        if not window.get("inherit", True):
            width, height = int(window.get("width") or 0), int(window.get("height") or 0)
            if width and height:
                return width, height
        global_window = self.app.config.get("window", {}) or {}
        return int(global_window.get("width") or 0), int(global_window.get("height") or 0)

    def _assets_root(self, resolved: ResolvedVersion) -> Path:
        if resolved.asset_index_id:
            virtual = self.paths.assets / "virtual" / resolved.asset_index_id
            if virtual.is_dir():
                return virtual
        return self.paths.assets

    def _variables(self, **kwargs: Any) -> dict[str, str]:
        resolved = kwargs["resolved"]
        profile = kwargs["profile"]
        account = kwargs["account"]
        width, height = kwargs["width"], kwargs["height"]
        return {
            "auth_player_name": account.get("username") or "Player",
            "auth_uuid": account.get("uuid") or "",
            "auth_access_token": account.get("access_token") or "0",
            "auth_session": account.get("access_token") or "0",
            "user_type": "msa" if account.get("type") == "msa" else "legacy",
            "user_properties": "{}",
            "clientid": str(account.get("client_id") or ""),
            "auth_xuid": str(account.get("xuid") or ""),
            "version_name": resolved.id,
            "version_type": resolved.kind,
            "game_directory": str(kwargs["game_dir"]),
            "assets_root": str(kwargs["assets_root"]),
            "assets_index_name": resolved.asset_index_id or "legacy",
            "natives_directory": str(kwargs["natives"]),
            "classpath": kwargs["classpath"],
            "classpath_separator": os.pathsep,
            "library_directory": str(self.paths.libraries),
            "launcher_name": "MLLauncher",
            "launcher_version": __version__,
            "resolution_width": str(width) if width else "",
            "resolution_height": str(height) if height else "",
            "game_assets": str(kwargs["assets_root"]),
        }

    def _substitute(self, text: str, variables: dict[str, str]) -> str:
        return PLACEHOLDER.sub(lambda m: variables.get(m.group(1), m.group(0)), text)

    def _jvm_arguments(
        self,
        resolved: ResolvedVersion,
        features: dict[str, bool],
        variables: dict[str, str],
        memory: dict[str, str],
    ) -> list[str]:
        result = [f"-Xms{memory['xms']}", f"-Xmx{memory['xmx']}"]
        for arg in split_args(memory.get("jvm_args") or ""):
            if arg.strip():
                result.append(self._substitute(arg, variables))
        if resolved.legacy_forge and resolved.fml_libs:
            # FML 1.3–1.4 ищет lib/ в minecraftDir; уводим его в папку профиля,
            # чтобы ничего не писалось в %APPDATA%\.minecraft.
            result.append(
                f"-Dminecraft.applet.TargetDirectory={variables['game_directory']}"
            )
            # Старые подписи Forge (SHA1/DSA) отключены в свежих Java 8.
            result.append("-Djdk.jar.disabledAlgorithms=")
        if resolved.legacy_forge:
            # Патченный client.jar больше не совпадает с подписью Mojang,
            # но это ожидаемо: Forge 1.5.2–1.6.4 сам правит классы.
            result.append("-Dfml.ignoreInvalidMinecraftCertificates=true")

        raw = (resolved.arguments or {}).get("jvm") or []
        if raw:
            for item in raw:
                if isinstance(item, str):
                    result.append(self._substitute(item, variables))
                elif isinstance(item, dict) and rules_allow(item.get("rules"), features):
                    value = item.get("value")
                    for part in value if isinstance(value, list) else [value]:
                        if isinstance(part, str):
                            result.append(self._substitute(part, variables))
            if not any(arg == "-cp" or arg == "-classpath" for arg in result):
                result.extend(["-cp", variables["classpath"]])
        else:
            result.extend([
                f"-Djava.library.path={variables['natives_directory']}",
                "-cp",
                variables["classpath"],
            ])
        return result

    def _game_arguments(
        self,
        resolved: ResolvedVersion,
        features: dict[str, bool],
        variables: dict[str, str],
    ) -> list[str]:
        raw = (resolved.arguments or {}).get("game")
        result: list[str] = []
        if raw:
            for item in raw:
                if isinstance(item, str):
                    result.append(self._substitute(item, variables))
                elif isinstance(item, dict) and rules_allow(item.get("rules"), features):
                    value = item.get("value")
                    for part in value if isinstance(value, list) else [value]:
                        if isinstance(part, str):
                            result.append(self._substitute(part, variables))
            return result

        legacy = resolved.minecraft_arguments or ""
        for token in split_args(legacy):
            result.append(self._substitute(token, variables))
        return result


def read_options(game_dir: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    path = game_dir / "options.txt"
    if not path.is_file():
        return result
    for line in path.read_text("utf-8", "replace").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            result[key] = value
    return result
