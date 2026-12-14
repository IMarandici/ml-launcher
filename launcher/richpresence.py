"""Discord Rich Presence через локальный IPC.

Лаунчер подключается к уже запущенному Discord по named pipe
(Windows) или unix-сокету и отправляет статус: «в лаунчере» или
«играет в сборку». Никаких токенов и сетевых запросов — только
локальный канал Discord.
"""

from __future__ import annotations

import json
import os
import re
import socket
import struct
import sys
import threading
import time
import uuid
from typing import Any

if sys.platform.startswith("win"):
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _PeekNamedPipe = _kernel32.PeekNamedPipe
    _PeekNamedPipe.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _PeekNamedPipe.restype = wintypes.BOOL
else:
    import select

OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4
MAX_FRAME = 1024 * 1024
CLIENT_ID_RE = re.compile(r"^\d{15,25}$")
ASSET_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RECONNECT_DELAY = 15.0
LOADER_NAMES = {
    "vanilla": "Vanilla",
    "fabric": "Fabric",
    "forge": "Forge",
    "neoforge": "NeoForge",
    "quilt": "Quilt",
}


def _ipc_paths():
    """Возможные адреса Discord IPC: сначала самые частые."""
    if sys.platform.startswith("win"):
        for index in range(10):
            yield rf"\\.\pipe\discord-ipc-{index}"
        return
    bases: list[str] = []
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        bases.append(runtime)
        bases.extend(
            os.path.join(runtime, app)
            for app in ("app/com.discordapp.Discord", "app/com.discordapp.DiscordCanary")
        )
    bases.extend(
        value for value in (os.environ.get("TMPDIR"), os.environ.get("TMP"), "/tmp") if value
    )
    for base in dict.fromkeys(bases):
        for index in range(10):
            yield os.path.join(base, f"discord-ipc-{index}")


def _open_stream(path: str):
    """Открывает канал Discord. Возвращает (поток, сокет для закрытия)."""
    if sys.platform.startswith("win"):
        return open(path, "r+b", buffering=0), None
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    sock.connect(path)
    sock.settimeout(None)
    return sock.makefile("rwb", buffering=0), sock


def _read_exact(stream: Any, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            raise EOFError("Discord IPC закрыт")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def encode_frame(op: int, payload: dict[str, Any]) -> bytes:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_FRAME:
        raise ValueError("Слишком большой кадр Discord IPC")
    return struct.pack("<II", op, len(data)) + data


def _pipe_available(stream: Any) -> int:
    """Сколько байт ждёт в named pipe (Windows), без блокирующего read."""
    handle = msvcrt.get_osfhandle(stream.fileno())
    available = wintypes.DWORD(0)
    if not _PeekNamedPipe(
        handle, None, 0, None, ctypes.byref(available), None
    ):
        raise OSError(ctypes.get_last_error(), "PeekNamedPipe failed")
    return int(available.value)


class DiscordConnection:
    """Одно подключение к Discord: рукопожатие, ping и отправка статуса.

    Чтение неблокирующее: Windows-канал опрашивается через PeekNamedPipe,
    unix-сокет — через select. Поэтому close() не ждёт застрявший read().
    """

    def __init__(self, path: str, client_id: str):
        self.path = path
        self.client_id = client_id
        self._stream, self._sock = _open_stream(path)
        self._lock = threading.RLock()
        self._alive = True
        self._ready = False
        self._error = ""
        try:
            self._send(OP_HANDSHAKE, {"v": 1, "client_id": client_id})
        except Exception:
            self.close()
            raise

    @property
    def alive(self) -> bool:
        return self._alive and not self._error

    @property
    def error(self) -> str:
        return self._error

    def wait_ready(self, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            try:
                self.poll()
            except Exception as exc:  # noqa: BLE001
                self._error = str(exc) or "Discord IPC закрыт"
                self._alive = False
                return False
            if self._ready:
                return self.alive
            if not self._alive:
                return False
            time.sleep(0.02)
        return False

    def _send(self, op: int, payload: dict[str, Any]) -> None:
        frame = encode_frame(op, payload)
        with self._lock:
            if not self._alive:
                raise OSError("Discord IPC закрыт")
            view = memoryview(frame)
            while view:
                written = self._stream.write(view)
                if not written:
                    raise OSError("Не удалось записать в Discord IPC")
                view = view[written:]

    def send_activity(self, activity: dict[str, Any] | None) -> None:
        payload = {
            "cmd": "SET_ACTIVITY",
            "args": {"pid": os.getpid(), "activity": activity},
            "nonce": uuid.uuid4().hex,
        }
        self._send(OP_FRAME, payload)

    def poll(self) -> None:
        """Обрабатывает все уже пришедшие кадры, не блокируясь на пустом канале."""
        with self._lock:
            while self._alive:
                if sys.platform.startswith("win"):
                    available = _pipe_available(self._stream)
                    if available < 8:
                        return
                else:
                    readable, _, _ = select.select([self._sock], [], [], 0)
                    if not readable:
                        return
                header = _read_exact(self._stream, 8)
                op, length = struct.unpack("<II", header)
                if length > MAX_FRAME:
                    raise ValueError("Слишком большой кадр Discord IPC")
                data = _read_exact(self._stream, length) if length else b""
                if op == OP_PING:
                    self._send(OP_PONG, json.loads(data) if data else {})
                elif op == OP_CLOSE:
                    self._alive = False
                    return
                elif op == OP_FRAME:
                    try:
                        message = json.loads(data)
                    except ValueError:
                        continue
                    event = str(message.get("evt") or "")
                    if event == "READY":
                        self._ready = True
                    elif event == "ERROR":
                        payload = message.get("data")
                        if isinstance(payload, dict):
                            self._error = str(payload.get("message") or "Ошибка Discord")
                        else:
                            self._error = "Ошибка Discord"
                        self._alive = False
                        return

    def close(self) -> None:
        with self._lock:
            self._alive = False
            if self._sock is not None:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    self._sock.close()
                except OSError:
                    pass
            try:
                self._stream.close()
            except Exception:  # noqa: BLE001
                pass


def _clip(value: Any, limit: int = 128) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) < 2:
        return "Minecraft"
    return text[:limit]


class RichPresenceService:
    def __init__(self, app: Any):
        self.app = app
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_stop: threading.Event | None = None
        self._conn: DiscordConnection | None = None
        self._connected = False
        self._last_error = ""
        self._enabled = False
        self._client_id = ""
        self._large_image = ""
        self._mode = "idle"
        self._profile: dict[str, Any] | None = None
        self._activity: dict[str, Any] | None = None
        self.refresh_config()

    # ------------------------------------------------------------- settings
    def _read_settings(self) -> tuple[bool, str, str, str]:
        data = self.app.config.get("discord", {}) or {}
        if not isinstance(data, dict):
            data = {}
        enabled = bool(data.get("enabled", True))
        client_id = str(data.get("client_id") or "").strip()
        config_error = ""
        if client_id and not CLIENT_ID_RE.match(client_id):
            config_error = "Application ID Discord должен состоять из цифр"
            client_id = ""
        large_image = str(data.get("large_image") or "").strip()
        if large_image and not ASSET_KEY_RE.match(large_image):
            config_error = "Ключ картинки Discord: только буквы, цифры, _ и -"
            large_image = ""
        return enabled, client_id, large_image, config_error

    def refresh_config(self) -> None:
        """Перечитывает настройки; при смене ID перезапускает подключение."""
        enabled, client_id, large_image, config_error = self._read_settings()
        with self._lock:
            changed = (enabled, client_id, large_image) != (
                self._enabled, self._client_id, self._large_image
            )
            self._enabled = enabled
            self._client_id = client_id
            self._large_image = large_image
            if config_error:
                self._last_error = config_error
            elif changed:
                self._last_error = ""
            self._render_locked()
        if changed:
            self._stop_worker()
            self._connected = False
            if enabled and client_id:
                self._start_worker()
        self._wake.set()

    # ------------------------------------------------------------- activity
    def idle(self) -> None:
        with self._lock:
            self._mode = "idle"
            self._profile = None
            self._render_locked()
        self._wake.set()

    def playing(self, profile: dict[str, Any]) -> None:
        with self._lock:
            self._mode = "playing"
            self._profile = dict(profile or {})
            self._render_locked()
        self._wake.set()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "client_id": self._client_id,
                "configured": bool(self._client_id),
                "connected": self._connected,
                "error": self._last_error,
                "mode": self._mode,
                "activity": self._activity,
            }

    def stop(self) -> None:
        self._enabled = False
        self._stop_worker()
        self._connected = False

    # ------------------------------------------------------------- rendering
    def _t(self, key: str, **params: Any) -> str:
        try:
            return self.app.i18n.t(key, self.app.language, **params)
        except Exception:  # noqa: BLE001
            return key

    def _render_locked(self) -> None:
        if self._mode == "playing" and self._profile:
            self._activity = self._build_playing(self._profile)
        else:
            self._activity = self._build_idle()

    def _build_idle(self) -> dict[str, Any]:
        return self._activity_payload(
            self._t("richpresence.idle_details"),
            self._t("richpresence.idle_state"),
        )

    def _build_playing(self, profile: dict[str, Any]) -> dict[str, Any]:
        name = _clip(profile.get("name") or "Minecraft", 128)
        mc = str(profile.get("mc_version") or "").strip()
        loader = str(profile.get("loader") or "vanilla").lower()
        loader_version = str(profile.get("loader_version") or "").strip()
        loader_name = LOADER_NAMES.get(loader, loader.title() or "Vanilla")
        loader_text = loader_name if loader == "vanilla" else f"{loader_name} {loader_version}".strip()
        state = self._t("richpresence.playing_state", mc=mc or "?", loader=loader_text)
        return self._activity_payload(name, state, self._profile_image(profile))

    @staticmethod
    def _profile_image(profile: dict[str, Any]) -> str:
        """Иконка профиля для Discord, если это публичная http(s)-ссылка."""
        icon = str(profile.get("icon") or "").strip()
        if len(icon) <= 300 and re.match(r"^https?://", icon, re.I):
            return icon
        return ""

    def _activity_payload(
        self, details: Any, state: Any, image: str = ""
    ) -> dict[str, Any]:
        details_text = _clip(details)
        activity = {
            "details": details_text,
            "state": _clip(state),
            "instance": True,
        }
        image = image or self._large_image
        if image:
            activity["assets"] = {
                "large_image": image,
                "large_text": details_text,
            }
        return activity

    # --------------------------------------------------------------- worker
    def _start_worker(self) -> None:
        stop = threading.Event()
        self._worker_stop = stop
        self._thread = threading.Thread(
            target=self._worker, args=(stop,), daemon=True, name="discord-rpc"
        )
        self._thread.start()

    def _stop_worker(self) -> None:
        stop = self._worker_stop
        self._worker_stop = None
        if stop is not None:
            stop.set()
        conn = self._conn
        self._conn = None
        if conn is not None:
            conn.close()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)

    def _connect(self) -> DiscordConnection | None:
        for path in _ipc_paths():
            try:
                conn = DiscordConnection(path, self._client_id)
            except (OSError, ValueError, EOFError):
                continue
            if conn.wait_ready(2.0):
                return conn
            error = conn.error
            conn.close()
            if error:
                self._last_error = error
                return None
        return None

    def _worker(self, stop: threading.Event) -> None:
        delay = 0.0
        while not stop.is_set():
            if delay:
                if self._wake.wait(delay):
                    self._wake.clear()
                if stop.is_set():
                    break
                delay = 0.0
            if not self._enabled or not self._client_id:
                break
            conn = self._connect()
            if conn is None or self._worker_stop is not stop:
                if conn is not None:
                    conn.close()
                if not self._last_error:
                    self._last_error = "Discord не запущен или IPC недоступен"
                delay = RECONNECT_DELAY
                continue
            self._conn = conn
            self._connected = True
            self._last_error = ""
            last: Any = object()
            try:
                while not stop.is_set():
                    activity = self._activity
                    if activity != last:
                        conn.send_activity(activity)
                        last = activity
                    conn.poll()
                    if not conn.alive:
                        break
                    if self._wake.wait(0.2):
                        self._wake.clear()
                try:
                    conn.send_activity(None)
                except Exception:  # noqa: BLE001
                    pass
            except Exception as exc:  # noqa: BLE001
                self._last_error = str(exc)[:200]
            finally:
                if self._worker_stop is stop:
                    self._connected = False
                    self._conn = None
                conn.close()
            if not stop.is_set():
                delay = RECONNECT_DELAY
        if self._worker_stop is stop:
            self._connected = False
            self._conn = None
