"""Код сборки: компактный обмен списком модов между лаунчерами.

Код содержит версию Minecraft, загрузчик и точные версии файлов из
Modrinth/CurseForge. Сам код — сжатый JSON в base64url; файлы модов
скачиваются из каталогов, поэтому код остаётся коротким.
"""

from __future__ import annotations

import base64
import json
import re
import zlib
from typing import Any

from .mods import FOLDERS, normalize_type
from .tasks import TaskSlice

PACK_PREFIX = "MLP1:"
MAX_CODE = 512 * 1024
MAX_MODS = 1000
SAFE_LOADERS = {"vanilla", "fabric", "forge", "neoforge"}
_VERSION_RE = re.compile(r"^[A-Za-z0-9._+\- ]{1,64}$")


class PackCodeError(RuntimeError):
    pass


def encode_pack(manifest: dict[str, Any]) -> str:
    raw = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    packed = zlib.compress(raw, 9)
    return PACK_PREFIX + base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


def decode_pack(code: str) -> dict[str, Any]:
    text = "".join(str(code or "").split())
    if not text.startswith(PACK_PREFIX):
        raise PackCodeError("Код сборки должен начинаться с MLP1:")
    raw_code = text[len(PACK_PREFIX):]
    if not raw_code:
        raise PackCodeError("Пустой код сборки")
    try:
        padding = "=" * (-len(raw_code) % 4)
        packed = base64.urlsafe_b64decode(raw_code + padding)
        if len(packed) > MAX_CODE:
            raise PackCodeError("Код сборки слишком большой")
        decompressor = zlib.decompressobj()
        raw = decompressor.decompress(packed, MAX_CODE + 1)
        if len(raw) > MAX_CODE or decompressor.unconsumed_tail:
            raise PackCodeError("Код сборки слишком большой")
    except PackCodeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PackCodeError("Не удалось прочитать код сборки") from exc
    if len(raw) > MAX_CODE:
        raise PackCodeError("Код сборки слишком большой")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackCodeError("В коде сборки повреждён JSON") from exc
    return validate_manifest(data)


def _text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    return text[:limit]


def validate_manifest(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise PackCodeError("Некорректный код сборки")
    try:
        version = int(data.get("v") or 0)
    except (TypeError, ValueError) as exc:
        raise PackCodeError("Некорректная версия кода сборки") from exc
    if version != 1:
        raise PackCodeError("Неподдерживаемая версия кода сборки")
    name = _text(data.get("name"), 80) or "Сборка друга"
    mc = _text(data.get("mc"), 32)
    if not mc or not _VERSION_RE.match(mc):
        raise PackCodeError("В коде не указана корректная версия Minecraft")
    loader = _text(data.get("loader"), 16).lower() or "vanilla"
    if loader not in SAFE_LOADERS:
        raise PackCodeError(f"Неизвестный загрузчик: {loader}")
    loader_version = _text(data.get("loader_version"), 64)
    if loader != "vanilla" and not loader_version:
        raise PackCodeError("В коде не указана версия загрузчика")
    icon = _text(data.get("icon"), 4096)
    if icon and not re.match(r"^https?://", icon, re.I):
        icon = ""
    entries = data.get("mods") or []
    if not isinstance(entries, list):
        raise PackCodeError("Список файлов в коде повреждён")
    if len(entries) > MAX_MODS:
        raise PackCodeError("В сборке слишком много файлов")

    mods: list[dict[str, str]] = []
    skipped: list[str] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        provider = str(item.get("provider") or "").lower()
        project_id = _text(item.get("project_id"), 64)
        version_id = _text(item.get("version_id"), 128)
        filename = _text(item.get("filename"), 255)
        kind = normalize_type(item.get("kind") or "mod")
        if provider not in ("modrinth", "curseforge") or not project_id:
            skipped.append(filename or project_id or "файл")
            continue
        if provider == "curseforge" and not project_id.isdigit():
            skipped.append(filename or project_id)
            continue
        mods.append({
            "provider": provider,
            "project_id": project_id,
            "version_id": version_id,
            "kind": kind,
            "filename": filename,
        })

    memory = data.get("memory")
    window = data.get("window")
    return {
        "v": 1,
        "name": name,
        "mc": mc,
        "loader": loader,
        "loader_version": loader_version,
        "icon": icon,
        "mods": mods,
        "skipped": skipped,
        "memory": memory if isinstance(memory, dict) else {},
        "window": window if isinstance(window, dict) else {},
    }


def manifest_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    mods = manifest.get("mods") or []
    return {
        "name": manifest.get("name"),
        "mc": manifest.get("mc"),
        "loader": manifest.get("loader"),
        "loader_version": manifest.get("loader_version"),
        "icon": manifest.get("icon"),
        "mods": len(mods),
        "kinds": {
            kind: sum(1 for item in mods if item.get("kind") == kind)
            for kind in FOLDERS
        },
        "skipped": list(manifest.get("skipped") or []),
    }


class PackCodeService:
    def __init__(self, app: Any):
        self.app = app

    def build(self, profile_id: str) -> dict[str, Any]:
        profile = self.app.profiles.get(profile_id)
        mods: list[dict[str, str]] = []
        skipped: list[str] = []
        for item in profile.get("mods") or []:
            if not isinstance(item, dict):
                continue
            provider = str(item.get("provider") or "").lower()
            project_id = str(item.get("project_id") or "").strip()
            filename = str(item.get("filename") or _filename(item.get("file")) or "").strip()
            if provider not in ("modrinth", "curseforge") or not project_id:
                skipped.append(filename or str(item.get("name") or "файл"))
                continue
            mods.append({
                "provider": provider,
                "project_id": project_id,
                "version_id": str(item.get("version_id") or ""),
                "kind": normalize_type(item.get("kind") or "mod"),
                "filename": filename,
            })
        manifest = {
            "v": 1,
            "name": str(profile.get("name") or "Сборка"),
            "mc": str(profile.get("mc_version") or ""),
            "loader": str(profile.get("loader") or "vanilla"),
            "loader_version": str(profile.get("loader_version") or ""),
            "icon": str(profile.get("icon") or ""),
            "memory": profile.get("memory") or {},
            "window": profile.get("window") or {},
            "mods": mods,
        }
        code = encode_pack(manifest)
        return {
            "code": code,
            "manifest": manifest_summary(manifest),
            "skipped": skipped,
            "size": len(code),
        }

    def preview(self, code: str) -> dict[str, Any]:
        manifest = decode_pack(code)
        return {
            "manifest": manifest_summary(manifest),
            "mods": list(manifest.get("mods") or []),
            "skipped": list(manifest.get("skipped") or []),
        }

    def install(self, code: str, task: Any, name: str | None = None) -> dict[str, Any]:
        manifest = decode_pack(code)
        profile_name = _text(name, 80) or f"{manifest['name']} · друг"
        payload: dict[str, Any] = {
            "name": profile_name,
            "mc_version": manifest["mc"],
            "loader": manifest["loader"],
            "loader_version": manifest["loader_version"],
            "icon": manifest.get("icon") or "",
        }
        memory = manifest.get("memory") or {}
        window = manifest.get("window") or {}
        if memory:
            payload["memory"] = memory
        if window:
            payload["window"] = window

        profile = None
        installed = 0
        skipped: list[dict[str, str]] = []
        try:
            task.progress(1, stage="pack.profile", detail=profile_name)
            profile = self.app.profiles.create(payload)
            task.progress(4, stage="pack.install", detail=profile.get("name") or "")
            self.app.profiles.install(profile["id"], TaskSlice(task, 5, 45))
            entries = manifest.get("mods") or []
            total = max(1, len(entries))
            for index, item in enumerate(entries, start=1):
                task.check_cancelled()
                low = 45 + 53 * (index - 1) / total
                high = 45 + 53 * index / total
                try:
                    self.app.mods.install(
                        profile["id"],
                        item["provider"],
                        item["project_id"],
                        version_id=item.get("version_id") or None,
                        kind=item.get("kind") or "mod",
                        task=TaskSlice(task, low, high),
                    )
                    installed += 1
                except Exception as exc:  # noqa: BLE001
                    detail = item.get("filename") or f"{item['provider']}:{item['project_id']}"
                    skipped.append({"name": detail, "error": str(exc)[:240]})
                    task.log(f"Не установлен {detail}: {exc}")
            task.progress(100, stage="pack.done", detail=profile.get("name") or "")
            return {
                "profile_id": profile["id"],
                "profile_name": profile.get("name"),
                "installed": installed,
                "skipped": skipped,
                "manifest": manifest_summary(manifest),
            }
        except Exception:
            # Неудачная сборка не должна оставлять полупустой профиль.
            if profile is not None:
                try:
                    self.app.profiles.delete(profile["id"], keep_files=False)
                except Exception:  # noqa: BLE001
                    pass
            raise


def _filename(value: Any) -> str:
    """Имя файла из относительного пути без обращения к файловой системе."""
    text = str(value or "").replace("\\", "/").rstrip("/")
    return text.rsplit("/", 1)[-1] if text else ""
