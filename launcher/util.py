"""Вспомогательные функции: работа с JSON, хешами, zip-архивами."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterable


# --------------------------------------------------------------------- JSON
def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def write_json(path: Path, payload: Any) -> None:
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write(path, data)


# -------------------------------------------------------------------- hashes
def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha512_file(path: Path) -> str:
    digest = hashlib.sha512()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path: Path, sha1: str | None, size: int | None) -> bool:
    try:
        if not path.is_file():
            return False
        if size is not None and path.stat().st_size != int(size):
            return False
        if sha1 and sha1_file(path).lower() != sha1.lower():
            return False
        return True
    except OSError:
        return False


# --------------------------------------------------------------------- misc
def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}{raw}"


def offline_uuid(username: str) -> str:
    """UUID в стиле offline-режима Minecraft (md5 от 'OfflinePlayer:<ник>')."""
    digest = hashlib.md5(f"OfflinePlayer:{username}".encode("utf-8")).digest()
    return str(uuid.UUID(bytes=digest, version=3))


def human_size(num: int | float) -> str:
    value = float(num)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if value < 1024 or unit == "ТБ":
            return f"{value:.0f} {unit}" if unit == "Б" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} ТБ"


def safe_filename(name: str, fallback: str = "file") -> str:
    name = Path(str(name or "")).name.strip()
    cleaned = "".join(ch for ch in name if ch.isalnum() or ch in " ._-()[]")
    cleaned = cleaned.strip(" .")
    return cleaned or fallback


def parse_size(text: str, default: str = "2G") -> str:
    """Нормализует объём памяти вида '2G', '512m', '4096'."""
    raw = str(text or "").strip().upper()
    if not raw:
        return default
    if raw.isdigit():
        return f"{raw}M"
    if raw[-1] in "MG" and raw[:-1].isdigit():
        return raw
    return default


def memory_mb(text: str) -> int:
    raw = parse_size(text)
    number = int(raw[:-1])
    return number * 1024 if raw.endswith("G") else number


# ---------------------------------------------------------------------- zip
class UnsafeArchiveError(ValueError):
    pass


def _zip_member_target(target: Path, name: str) -> Path:
    name = name.replace("\\", "/")
    candidate = (target / name).resolve()
    try:
        candidate.relative_to(target.resolve())
    except ValueError as exc:
        raise UnsafeArchiveError(f"Небезопасный путь в архиве: {name}") from exc
    return candidate


def extract_zip(
    archive: Path,
    target: Path,
    *,
    skip: Iterable[str] = (),
    on_file: Callable[[str, int], None] | None = None,
) -> list[str]:
    """Распаковывает zip, защищаясь от path traversal. Возвращает список файлов."""
    target.mkdir(parents=True, exist_ok=True)
    skipped = tuple(skip)
    extracted: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        total = len(infos)
        for index, info in enumerate(infos, start=1):
            name = info.filename
            if info.is_dir():
                _zip_member_target(target, name).mkdir(parents=True, exist_ok=True)
                continue
            if any(part and name.startswith(part) for part in skipped):
                continue
            dest = _zip_member_target(target, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 256)
            extracted.append(name)
            if on_file:
                on_file(name, int(index * 100 / max(total, 1)))
    return extracted


def zip_tree(
    archive: Path,
    root: Path,
    entries: Iterable[tuple[Path, str]],
    *,
    on_file: Callable[[str, int], None] | None = None,
) -> None:
    """Создаёт zip. entries — пары (локальный путь, имя внутри архива)."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    pairs = list(entries)
    total = max(len(pairs), 1)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for index, (local, arcname) in enumerate(pairs, start=1):
            if local.is_dir():
                for file in sorted(local.rglob("*")):
                    if not file.is_file():
                        continue
                    rel = file.relative_to(local).as_posix()
                    zf.write(file, f"{arcname.rstrip('/')}/{rel}")
            elif local.is_file():
                zf.write(local, arcname)
            if on_file:
                on_file(arcname, int(index * 100 / total))


def b64decode(data: str) -> bytes:
    return base64.b64decode(data)
