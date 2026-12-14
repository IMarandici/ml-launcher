"""Обновления из GitHub Releases.

Лаунчер сравнивает свою версию с последним релизом, скачивает
``MLLauncher.exe`` (проверяя SHA-256 из GitHub) и перезапускается.
На Windows нельзя заменить запущенный exe, поэтому старый процесс выходит,
а отдельный PowerShell-скрипт ждёт его завершения, подменяет файл и
запускает новую версию.

Приватный репозиторий требует токен: он берётся из настроек, переменной
окружения ``ML_UPDATE_TOKEN`` или из вшитого при сборке
``launcher/_build_secrets.py`` (файл не попадает в git).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .net import HttpStatusError, NetworkError
from .tasks import Task
from .util import read_json, sha256_file, write_json

GITHUB_API = "https://api.github.com"
DEFAULT_ASSET = "MLLauncher.exe"
API_VERSION = "2022-11-28"

# Код запуска без окна консоли (CREATE_NO_WINDOW).
CREATE_NO_WINDOW = 0x08000000


class UpdateError(RuntimeError):
    """Обновление невозможно; текст показывается пользователю."""


def embedded() -> dict[str, str]:
    """Репозиторий и токен, вшитые при сборке (launcher/_build_secrets.py)."""
    values = {"repo": "", "token": ""}
    try:
        from . import _build_secrets  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return values
    for key in values:
        value = getattr(_build_secrets, key.upper(), "")
        if value:
            values[key] = str(value).strip()
    return values


def normalize_version(text: str) -> str:
    value = str(text or "").strip()
    return re.sub(r"^[vV]\s*", "", value).strip()


def version_key(text: str) -> tuple[tuple[int, ...], int]:
    """Ключ сравнения версий: (числа, 1 для релиза / 0 для пре-релиза)."""
    raw = normalize_version(text)
    if not raw:
        return ((0, 0, 0), 0)
    main, _, pre = raw.partition("-")
    main = main.split("+")[0]
    parts: list[int] = []
    for chunk in main.split("."):
        digits = re.sub(r"\D", "", chunk)
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    # 1.4.0 новее, чем 1.4.0-beta.
    return (tuple(parts), 0 if pre else 1)


def is_newer(latest: str, current: str) -> bool:
    return version_key(latest) > version_key(current)


def release_asset(release: dict, preferred: str = DEFAULT_ASSET) -> dict | None:
    """Файл релиза: сначала точное имя, затем любой .exe."""
    assets = release.get("assets") or []
    if not isinstance(assets, list):
        return None
    files = [item for item in assets if isinstance(item, dict) and item.get("name")]
    for asset in files:
        if str(asset["name"]).lower() == str(preferred).lower():
            return asset
    for asset in files:
        if str(asset["name"]).lower().endswith(".exe"):
            return asset
    return None


def asset_sha256(asset: dict) -> str:
    """SHA-256 из поля digest (GitHub считает его при загрузке файла)."""
    digest = str(asset.get("digest") or "")
    if digest.lower().startswith("sha256:"):
        value = digest.split(":", 1)[1].strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", value):
            return value
    return ""


def _ps_quote(value: str) -> str:
    """Строковый литерал PowerShell в одинарных кавычках."""
    return "'" + str(value).replace("'", "''") + "'"


class UpdateService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths
        self._lock = threading.RLock()
        self._last: dict[str, Any] | None = None
        self._load_cached()

    # ------------------------------------------------------------- настройки
    @property
    def _config(self) -> dict[str, Any]:
        value = self.app.config.get("updates", {}) or {}
        return value if isinstance(value, dict) else {}

    def repo(self) -> str:
        value = str(self._config.get("repo") or "").strip()
        if not value:
            value = embedded()["repo"]
        return value.strip().strip("/")

    def token(self) -> str:
        value = str(self._config.get("token") or "").strip()
        if value:
            return value
        env = str(os.environ.get("ML_UPDATE_TOKEN") or "").strip()
        return env or embedded()["token"]

    def api_base(self) -> str:
        value = str(self._config.get("api") or GITHUB_API).strip().rstrip("/")
        if value.startswith(("http://", "https://")):
            return value
        return GITHUB_API

    def asset_name(self) -> str:
        return str(self._config.get("asset") or DEFAULT_ASSET).strip() or DEFAULT_ASSET

    @staticmethod
    def supported() -> bool:
        """Подменять работающий exe можно только у собранного приложения."""
        return bool(getattr(sys, "frozen", False))

    def status(self) -> dict[str, Any]:
        last = self.last() or {}
        pending = self.pending()
        return {
            "supported": self.supported(),
            "repo": self.repo(),
            "token_set": bool(self.token()),
            "auto_check": bool(self._config.get("auto_check", True)),
            "current": self.app.version,
            "latest": last.get("latest") or "",
            "available": bool(last.get("available")),
            "checked_at": last.get("checked_at") or 0,
            "pending": pending is not None,
            "pending_version": str((pending or {}).get("version") or ""),
        }

    # ------------------------------------------------------------------ кэш
    @property
    def _cache_file(self) -> Path:
        return self.paths.updates / "last_check.json"

    @property
    def _pending_file(self) -> Path:
        return self.paths.updates / "pending.json"

    def last(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._last) if self._last else None

    def _load_cached(self) -> None:
        data = read_json(self._cache_file, None)
        if isinstance(data, dict) and data.get("latest"):
            self._last = data

    def pending(self) -> dict[str, Any] | None:
        data = read_json(self._pending_file, None)
        if not isinstance(data, dict):
            return None
        try:
            path = self.paths.ensure(str(data.get("path") or ""))
        except Exception:  # noqa: BLE001
            return None
        if not path.is_file():
            return None
        data["path"] = str(path)
        return data

    def _remember(self, result: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._last = result
        try:
            write_json(self._cache_file, result)
        except OSError:
            pass
        return result

    # ------------------------------------------------------------- проверка
    def _headers(self, accept: str = "application/vnd.github+json") -> dict[str, str]:
        headers = {"Accept": accept, "X-GitHub-Api-Version": API_VERSION}
        token = self.token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def check(self, *, current: str | None = None, timeout: int = 25) -> dict[str, Any]:
        repo = self.repo()
        if not repo:
            raise UpdateError("Не настроен репозиторий обновлений")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise UpdateError("Репозиторий должен быть в формате владелец/имя")
        current = normalize_version(current or self.app.version)
        url = f"{self.api_base()}/repos/{repo}/releases/latest"
        try:
            raw = self.app.http.request("GET", url, headers=self._headers(), timeout=timeout)
        except HttpStatusError as exc:
            if exc.status == 404:
                raise UpdateError("В репозитории пока нет опубликованных релизов") from exc
            if exc.status in (401, 403):
                raise UpdateError(
                    "GitHub не выдал релиз: проверьте токен доступа к приватному репозиторию"
                ) from exc
            if exc.status == 429:
                raise UpdateError("GitHub ограничил частоту запросов, попробуйте позже") from exc
            raise UpdateError(f"GitHub ответил HTTP {exc.status}") from exc
        except NetworkError as exc:
            raise UpdateError(
                "Не удалось связаться с GitHub. Проверьте интернет или прокси в настройках."
            ) from exc
        try:
            release = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise UpdateError("GitHub вернул некорректный ответ") from exc
        if not isinstance(release, dict):
            raise UpdateError("GitHub вернул некорректный ответ")

        tag = str(release.get("tag_name") or release.get("name") or "")
        latest = normalize_version(tag)
        asset = release_asset(release, self.asset_name())
        asset_info = None
        if asset:
            asset_info = {
                "name": asset.get("name"),
                "size": int(asset.get("size") or 0),
                "url": asset.get("url") or asset.get("browser_download_url"),
                "browser_url": asset.get("browser_download_url") or "",
                "sha256": asset_sha256(asset),
            }
        result = {
            "available": bool(latest) and is_newer(latest, current),
            "current": current,
            "latest": latest,
            "tag": tag,
            "name": release.get("name") or tag,
            "notes": str(release.get("body") or "").strip()[:4000],
            "url": release.get("html_url") or "",
            "published_at": release.get("published_at") or "",
            "prerelease": bool(release.get("prerelease")),
            "asset": asset_info,
            "checked_at": time.time(),
        }
        return self._remember(result)

    # ------------------------------------------------------------- загрузка
    def _asset_request(self, asset: dict[str, Any]) -> tuple[str, dict[str, str]]:
        has_token = bool(self.token())
        api_url = str(asset.get("url") or "")
        browser_url = str(asset.get("browser_url") or "")
        if has_token and api_url:
            # Приватные файлы релиза отдаются только через API с Accept-заголовком.
            headers = self._headers("application/octet-stream")
            return api_url, headers
        if browser_url:
            return browser_url, {}
        return api_url, {}

    def download(self, task: Task, *, info: dict[str, Any] | None = None) -> dict[str, Any]:
        info = info or self.last() or self.check()
        if not info.get("available"):
            raise UpdateError("Обновлений нет")
        asset = info.get("asset") or {}
        if not asset.get("url"):
            raise UpdateError("В релизе нет файла MLLauncher.exe")
        version = normalize_version(str(info.get("latest") or ""))
        dest = self.paths.updates / f"MLLauncher-{version}.exe"
        url, headers = self._asset_request(asset)
        size = int(asset.get("size") or 0) or None

        task.progress(3, stage="update.download", detail=str(asset.get("name") or ""))

        def progress(done: int, total: int) -> None:
            percent = 4 + (done / total) * 92 if total else 50
            task.progress(percent, detail=f"{_human(done)} / {_human(total)}")

        task.log(f"Загрузка {asset.get('name')} ({_human(size or 0)})")
        self.app.http.download(
            url,
            dest,
            size=size,
            headers=headers,
            progress=progress,
            timeout=60,
            guard=task.check_cancelled,
        )
        task.check_cancelled()

        expected = str(asset.get("sha256") or "").lower()
        if expected:
            actual = sha256_file(dest).lower()
            if actual != expected:
                dest.unlink(missing_ok=True)
                raise UpdateError("Контрольная сумма скачанного файла не совпала")
            task.log("SHA-256 совпал")
        else:
            task.log("В релизе нет SHA-256, проверен только размер")

        pending = {
            "version": version,
            "path": str(dest),
            "sha256": expected,
            "size": int(dest.stat().st_size),
            "downloaded_at": time.time(),
        }
        write_json(self._pending_file, pending)
        task.progress(100, stage="update.ready")
        return pending

    # ------------------------------------------------------------ установка
    def restart_args(self) -> list[str]:
        args = getattr(self.app, "startup_args", None)
        if args is None:
            return ["--root", str(self.paths.root)]
        return [str(item) for item in args]

    def apply_script(
        self,
        *,
        target: Path,
        source: Path,
        args: list[str],
        pid: int,
        version: str,
    ) -> str:
        log_path = self.paths.updates / "apply.log"
        arguments = _ps_quote(json.dumps(args, ensure_ascii=False))
        return "\n".join(
            [
                "$ErrorActionPreference = 'SilentlyContinue'",
                f"$target = {_ps_quote(str(target))}",
                f"$source = {_ps_quote(str(source))}",
                f"$argsJson = {arguments}",
                f"$logPath = {_ps_quote(str(log_path))}",
                f"$newVersion = {_ps_quote(version)}",
                "function Write-Log([string]$message) {",
                "  $line = '[{0}] {1}' -f (Get-Date -Format 's'), $message",
                "  Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8",
                "}",
                "# Ждём, пока старый лаунчер освободит exe.",
                "for ($i = 0; $i -lt 240; $i++) {",
                f"  if (-not (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue)) {{ break }}",
                "  Start-Sleep -Milliseconds 250",
                "}",
                "$backup = $target + '.old'",
                "Copy-Item -LiteralPath $target -Destination $backup -Force",
                "$moved = $false",
                "for ($i = 0; $i -lt 120; $i++) {",
                "  Move-Item -LiteralPath $source -Destination $target -Force",
                "  if ($?) { $moved = $true; break }",
                "  Start-Sleep -Milliseconds 500",
                "}",
                "if (-not $moved) {",
                "  Write-Log ('не удалось заменить ' + $target)",
                "  exit 1",
                "}",
                "Write-Log ('обновлено до ' + $newVersion)",
                "$argv = ConvertFrom-Json -InputObject $argsJson",
                r"""$line = (@($argv) | Where-Object { $null -ne $_ } | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' '""",
                "if ($null -eq $line) { $line = '' }",
                "$workDir = Split-Path -Parent $target",
                "# Лаунчер мог быть запущен без аргументов (двойной клик): тогда",
                "# -ArgumentList не передаём вовсе, иначе Start-Process падает с NULL.",
                "function Start-Launcher([string]$arguments) {",
                "  if ($arguments) {",
                "    return Start-Process -FilePath $target -ArgumentList $arguments "
                "-WorkingDirectory $workDir -PassThru -ErrorAction Stop",
                "  }",
                "  return Start-Process -FilePath $target -WorkingDirectory $workDir "
                "-PassThru -ErrorAction Stop",
                "}",
                "Write-Log ('запуск: ' + $target + ' ' + $line)",
                "try {",
                "  $started = Start-Launcher $line",
                "  Write-Log ('новая версия запущена: pid ' + $started.Id)",
                "} catch {",
                "  Write-Log ('не удалось запустить: ' + $_.Exception.Message)",
                "  Copy-Item -LiteralPath $backup -Destination $target -Force",
                "  Write-Log 'откат к предыдущей версии'",
                "  try {",
                "    Start-Launcher $line | Out-Null",
                "  } catch { Write-Log ('откат не запустился: ' + $_.Exception.Message) }",
                "}",
                "Start-Sleep -Milliseconds 700",
                "Remove-Item -LiteralPath $PSCommandPath -Force",
                "",
            ]
        )

    def install(self, *, pid: int | None = None) -> dict[str, Any]:
        if not self.supported():
            raise UpdateError("Обновление доступно только для собранного MLLauncher.exe")
        pending = self.pending()
        if not pending:
            raise UpdateError("Сначала скачайте обновление")
        target = Path(sys.executable).resolve()
        source = self.paths.ensure(str(pending.get("path") or ""))
        if source.suffix.lower() != ".exe":
            raise UpdateError("Скачанный файл не является exe")
        if not source.is_file():
            raise UpdateError("Скачанный файл обновления не найден")
        # Если рядом с exe нельзя писать (Program Files без прав), лучше
        # сообщить об этом сейчас: после выхода лаунчер уже не вернуть.
        try:
            probe = target.parent / ".ml-update-write-test"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            raise UpdateError(
                f"Нет прав на замену {target.name} рядом с exe: {exc}"
            ) from exc

        script = self.paths.updates / "apply-update.ps1"
        script.write_text(
            self.apply_script(
                target=target,
                source=source,
                args=self.restart_args(),
                pid=pid or os.getpid(),
                version=str(pending.get("version") or ""),
            ),
            encoding="utf-8-sig",
        )
        _spawn(script)
        return {
            "restarting": True,
            "version": pending.get("version"),
            "script": str(script),
            "log": str(self.paths.updates / "apply.log"),
        }

    def discard(self) -> None:
        self._pending_file.unlink(missing_ok=True)


def _human(size: int) -> str:
    value = float(max(0, int(size or 0)))
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            return f"{value:.0f} {unit}" if unit == "Б" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} ГБ"


# PyInstaller onefile выставляет эти переменные своему дочернему процессу.
# Если передать их новому exe, bootloader решит, что уже распакован, и
# попытается работать из удалённого каталога _MEI — процесс сразу завершится.
PYI_ENV_KEYS = {"_MEIPASS", "_MEIPASS2"}
PYI_ENV_PREFIXES = ("_PYI_",)


def clean_environment() -> dict[str, str]:
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        if key in PYI_ENV_KEYS or key.startswith(PYI_ENV_PREFIXES):
            continue
        env[key] = value
    return env


def _spawn(script: Path) -> None:
    """Запускает скрипт обновления отдельно от текущего процесса."""
    if os.name != "nt":
        raise UpdateError("Автообновление поддерживается только на Windows")
    creationflags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script),
        ],
        creationflags=creationflags,
        close_fds=True,
        env=clean_environment(),
    )
