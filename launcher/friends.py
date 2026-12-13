"""Друзья по прямому подключению: код, статус и приглашения.

Сервис не требует центрального аккаунта: у каждого лаунчера есть
идентификатор и секрет, которые попадают в код друга. Пока лаунчер
запущен и приём включён, другие лаунчеры могут опросить его статус
по адресу из кода.

Это прямой обмен по HTTP. Для игры из разных сетей нужен проброс
порта (или туннель), для одной локальной сети всё работает сразу.
"""

from __future__ import annotations

import base64
import hmac
import json
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .util import now_iso, read_json, write_json

FRIEND_PREFIX = "MLF1:"
MAX_BODY = 256 * 1024
MAX_RESPONSE = 512 * 1024
REQUEST_TIMEOUT = 2.0
REFRESH_INTERVAL = 2.0
DEFAULT_PORT = 8899
SAFE_ID = r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$"


class FriendsError(RuntimeError):
    pass


class _FriendsServer(ThreadingHTTPServer):
    # На Windows SO_REUSEADDR позволяет двум процессам слушать один порт.
    # Для сервиса друзей это опасно: запросы начнут попадать не туда.
    allow_reuse_address = False
    daemon_threads = True


def _safe_name(value: Any, limit: int = 64) -> str:
    return str(value or "").strip()[:limit]


def _normalize_host(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].strip()
    if text.startswith("[") and "]" in text:
        return text[: text.index("]") + 1]
    if text.count(":") == 1:
        host, port = text.rsplit(":", 1)
        if port.isdigit():
            return host.strip()
    return text[:255]


def _normalize_server(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > 255:
        raise FriendsError("Адрес сервера слишком длинный")
    if any(char.isspace() for char in text):
        raise FriendsError("В адресе сервера не должно быть пробелов")
    if "://" in text:
        raise FriendsError("Укажите адрес без http:// — например, play.example.org:25565")
    if text.startswith("[") and "]" in text:
        host, rest = text[: text.index("]") + 1], text[text.index("]") + 1:]
        if rest and not rest.startswith(":"):
            raise FriendsError("Некорректный адрес сервера")
        port = rest[1:] if rest.startswith(":") else ""
    elif text.count(":") == 1:
        host, port = text.rsplit(":", 1)
    else:
        host, port = text, ""
    if not host or (port and (not port.isdigit() or not 1 <= int(port) <= 65535)):
        raise FriendsError("Некорректный адрес сервера")
    return text


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class FriendsService:
    def __init__(self, app: Any):
        self.app = app
        self.path = app.paths.friends_file
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._status: dict[str, dict[str, Any]] = {}
        self._outgoing: dict[str, Any] | None = None
        self._dismissed: set[str] = set()
        self._refresh_at = 0.0
        self._refreshing = False
        self.data = self._load()
        self._ensure_identity()

    # ------------------------------------------------------------------ data
    def _load(self) -> dict[str, Any]:
        raw = read_json(self.path, {}) or {}
        if not isinstance(raw, dict):
            raw = {}
        data = {
            "version": 1,
            "identity": {},
            "friends": [],
            "server": "",
            "profile_id": "",
        }
        if isinstance(raw.get("identity"), dict):
            data["identity"] = dict(raw["identity"])
        if isinstance(raw.get("friends"), list):
            data["friends"] = [item for item in raw["friends"] if isinstance(item, dict)]
        data["server"] = str(raw.get("server") or "")
        data["profile_id"] = str(raw.get("profile_id") or "")
        return data

    def _ensure_identity(self) -> None:
        identity = self.data.setdefault("identity", {})
        if not identity.get("id"):
            identity["id"] = "fr_" + secrets.token_urlsafe(6)
        if not identity.get("token"):
            identity["token"] = secrets.token_urlsafe(32)
        if identity.get("port") is None:
            identity["port"] = DEFAULT_PORT
        identity.setdefault("enabled", False)
        identity.setdefault("advertise_host", "")
        identity.setdefault("name", "")
        self._save()

    def _save(self) -> None:
        with self._lock:
            try:
                write_json(self.path, self.data)
            except OSError:
                pass

    @staticmethod
    def validate_server(value: str) -> str:
        return _normalize_server(value)

    @property
    def identity(self) -> dict[str, Any]:
        return self.data["identity"]

    @property
    def port(self) -> int:
        try:
            value = int(self.identity.get("port"))
        except (TypeError, ValueError):
            return DEFAULT_PORT
        return value if 0 <= value <= 65535 else DEFAULT_PORT

    @property
    def running(self) -> bool:
        return self._server is not None

    def display_name(self) -> str:
        configured = _safe_name(self.identity.get("name"))
        if configured:
            return configured
        try:
            account = self.app.accounts.active_account()
            return _safe_name((account or {}).get("username")) or "Player"
        except Exception:  # noqa: BLE001
            return "Player"

    def local_ip(self) -> str:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(0.4)
                sock.connect(("8.8.8.8", 80))
                value = sock.getsockname()[0]
                if value and not value.startswith("127."):
                    return value
            finally:
                sock.close()
        except OSError:
            pass
        try:
            value = socket.gethostbyname(socket.gethostname())
            if value and not value.startswith("127."):
                return value
        except OSError:
            pass
        return "127.0.0.1"

    def advertise_host(self) -> str:
        host = _normalize_host(self.identity.get("advertise_host"))
        return host or self.local_ip()

    # ------------------------------------------------------------------ code
    def friend_code(self) -> str:
        payload = {
            "v": 1,
            "id": self.identity["id"],
            "name": self.display_name(),
            "host": self.advertise_host(),
            "port": self.port,
            "token": self.identity["token"],
            "app": self.app.version,
        }
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return FRIEND_PREFIX + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii").rstrip("=")

    @staticmethod
    def decode_friend_code(code: str) -> dict[str, Any]:
        text = "".join(str(code or "").split())
        if not text.startswith(FRIEND_PREFIX):
            raise FriendsError("Код друга должен начинаться с MLF1:")
        raw_code = text[len(FRIEND_PREFIX):]
        if not raw_code:
            raise FriendsError("Пустой код друга")
        try:
            padding = "=" * (-len(raw_code) % 4)
            packed = base64.urlsafe_b64decode(raw_code + padding)
            if len(packed) > 64 * 1024:
                raise FriendsError("Код друга слишком большой")
            decompressor = zlib.decompressobj()
            raw = decompressor.decompress(packed, 64 * 1024 + 1)
            if len(raw) > 64 * 1024 or decompressor.unconsumed_tail:
                raise FriendsError("Код друга слишком большой")
            data = json.loads(raw.decode("utf-8"))
        except FriendsError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise FriendsError("Не удалось прочитать код друга") from exc
        if not isinstance(data, dict):
            raise FriendsError("Неподдерживаемый код друга")
        try:
            version = int(data.get("v") or 0)
        except (TypeError, ValueError) as exc:
            raise FriendsError("Неподдерживаемый код друга") from exc
        if version != 1:
            raise FriendsError("Неподдерживаемый код друга")
        friend_id = _safe_name(data.get("id"))
        name = _safe_name(data.get("name"))
        host = _normalize_host(data.get("host"))
        token = str(data.get("token") or "").strip()
        try:
            port = int(data.get("port") or 0)
        except (TypeError, ValueError):
            port = 0

        if not re.match(SAFE_ID, friend_id):
            raise FriendsError("В коде друга некорректный идентификатор")
        if not name:
            raise FriendsError("В коде друга нет имени")
        if not host or len(host) > 255:
            raise FriendsError("В коде друга нет адреса")
        if not 1 <= port <= 65535:
            raise FriendsError("В коде друга некорректный порт")
        if len(token) < 16 or len(token) > 128:
            raise FriendsError("В коде друга некорректный ключ")
        return {
            "id": friend_id,
            "name": name,
            "host": host,
            "port": port,
            "token": token,
            "version": _safe_name(data.get("app"), 32),
        }

    # ---------------------------------------------------------------- friends
    def add_friend(self, code: str) -> dict[str, Any]:
        parsed = self.decode_friend_code(code)
        if parsed["id"] == self.identity["id"]:
            raise FriendsError("Этот код принадлежит вашему лаунчеру")
        with self._lock:
            friends = [
                item for item in self.data.get("friends") or []
                if str(item.get("id")) != parsed["id"]
            ]
            friends.append({
                **parsed,
                "added_at": now_iso(),
            })
            self.data["friends"] = friends
            self._save()
        self.refresh(force=True)
        return self._friend_public(self._find_friend(parsed["id"]))

    def remove_friend(self, friend_id: str) -> None:
        with self._lock:
            self.data["friends"] = [
                item for item in self.data.get("friends") or []
                if str(item.get("id")) != str(friend_id)
            ]
            self._status.pop(str(friend_id), None)
            self._save()

    def _find_friend(self, friend_id: str) -> dict[str, Any]:
        for item in self.data.get("friends") or []:
            if str(item.get("id")) == str(friend_id):
                return item
        raise FriendsError("Друг не найден")

    def _friend_public(self, friend: dict[str, Any]) -> dict[str, Any]:
        friend_id = str(friend.get("id"))
        status = self._status.get(friend_id) or {}
        invite = status.get("invite")
        if isinstance(invite, dict) and str(invite.get("id")) in self._dismissed:
            invite = None
        return {
            "id": friend_id,
            "name": str(friend.get("name") or "Друг"),
            "host": str(friend.get("host") or ""),
            "port": int(friend.get("port") or 0),
            "address": f"{friend.get('host')}:{friend.get('port')}",
            "version": str(friend.get("version") or status.get("version") or ""),
            "added_at": str(friend.get("added_at") or ""),
            "online": bool(status.get("online")),
            "last_seen": str(status.get("last_seen") or ""),
            "profile": status.get("profile") or None,
            "playing": bool(status.get("playing")),
            "server": str(status.get("server") or ""),
            "invite": invite,
            "error": str(status.get("error") or ""),
        }

    # ---------------------------------------------------------------- network
    @staticmethod
    def _url(friend: dict[str, Any], path: str) -> str:
        host = str(friend.get("host") or "").strip()
        try:
            port = int(friend.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        if not host or not 1 <= port <= 65535:
            raise FriendsError("Некорректный адрес друга")
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{port}{path}"

    def _request(self, friend: dict[str, Any], path: str, *,
                 method: str = "GET", payload: dict | None = None,
                 timeout: float = REQUEST_TIMEOUT) -> dict[str, Any]:
        url = self._url(friend, path)
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {friend.get('token') or ''}",
            "Accept": "application/json",
            "X-ML-Friend": self.identity["id"],
            "User-Agent": f"MLLauncher/{self.app.version}",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with _opener.open(request, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE + 1)
        except urllib.error.HTTPError as exc:
            raise FriendsError(f"HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise FriendsError(f"Нет связи: {exc}") from exc
        if len(raw) > MAX_RESPONSE:
            raise FriendsError("Слишком большой ответ")
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError) as exc:
            raise FriendsError("Некорректный ответ друга") from exc
        if not isinstance(data, dict):
            raise FriendsError("Некорректный ответ друга")
        return data

    def refresh(self, force: bool = False) -> None:
        with self._refresh_lock:
            now = time.time()
            if self._refreshing:
                return
            if not force and now - self._refresh_at < REFRESH_INTERVAL:
                return
            self._refreshing = True
            try:
                friends = list(self.data.get("friends") or [])
                if not friends:
                    self._refresh_at = now
                    return
                with ThreadPoolExecutor(max_workers=min(8, len(friends))) as pool:
                    futures = {
                        str(friend.get("id")): pool.submit(self._request, friend, "/info")
                        for friend in friends
                    }
                    results: dict[str, Any] = {}
                    for friend_id, future in futures.items():
                        try:
                            results[friend_id] = future.result(timeout=REQUEST_TIMEOUT + 1)
                        except Exception as exc:  # noqa: BLE001
                            results[friend_id] = exc
                for friend in friends:
                    friend_id = str(friend.get("id"))
                    result = results.get(friend_id)
                    previous = self._status.get(friend_id) or {}
                    if isinstance(result, Exception):
                        self._status[friend_id] = {
                            **previous,
                            "online": False,
                            "error": str(result)[:160],
                        }
                        continue
                    if str(result.get("id") or "") != friend_id:
                        self._status[friend_id] = {
                            **previous,
                            "online": False,
                            "error": "Друг ответил другим кодом",
                        }
                        continue
                    invite = result.get("invite")
                    if not isinstance(invite, dict):
                        invite = None
                    else:
                        invite_id = str(invite.get("id") or "")
                        if invite_id in self._dismissed:
                            invite = None
                    self._status[friend_id] = {
                        "online": True,
                        "last_seen": now_iso(),
                        "version": str(result.get("version") or ""),
                        "profile": result.get("profile") if isinstance(result.get("profile"), dict) else None,
                        "playing": bool(result.get("playing")),
                        "server": str(result.get("server") or ""),
                        "invite": invite,
                        "error": "",
                    }
                self._refresh_at = now
            finally:
                self._refreshing = False

    # ------------------------------------------------------------- own status
    def suggested_server(self) -> str:
        """Адрес мира, открытого для сети, из свежих логов игры."""
        profile_id = str(self.data.get("profile_id") or "")
        if not profile_id:
            return ""
        try:
            logs = self.app.paths.profile_dir(profile_id) / "logs"
        except Exception:  # noqa: BLE001
            return ""
        if not logs.is_dir():
            return ""
        pattern = re.compile(r"Local game hosted on port (\d{2,5})")
        try:
            files = sorted(
                (item for item in logs.glob("*.log") if item.is_file()),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )[:5]
        except OSError:
            return ""
        for file in files:
            try:
                size = file.stat().st_size
                with file.open("rb") as handle:
                    if size > 256 * 1024:
                        handle.seek(size - 256 * 1024)
                    text = handle.read().decode("utf-8", "ignore")
            except OSError:
                continue
            matches = list(pattern.finditer(text))
            if not matches:
                continue
            port = int(matches[-1].group(1))
            if 1 <= port <= 65535:
                return f"{self.local_ip()}:{port}"
        return ""

    def _current_profile(self) -> dict[str, Any] | None:
        profile_id = str(self.data.get("profile_id") or "")
        if profile_id:
            try:
                profile = self.app.profiles.get(profile_id)
                return self._profile_public(profile)
            except Exception:  # noqa: BLE001
                pass
        return None

    @staticmethod
    def _profile_public(profile: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": profile.get("id"),
            "name": profile.get("name"),
            "mc_version": profile.get("mc_version"),
            "loader": profile.get("loader"),
            "loader_version": profile.get("loader_version"),
            "icon": profile.get("icon") or "",
        }

    def set_server(self, server: str, profile_id: str | None = None) -> None:
        address = _normalize_server(server)
        with self._lock:
            self.data["server"] = address
            if profile_id:
                self.data["profile_id"] = str(profile_id)
            self._save()

    def info(self, caller_id: str = "") -> dict[str, Any]:
        invite = self._outgoing
        if invite:
            to_id = str(invite.get("to_id") or "")
            if to_id and to_id != caller_id:
                invite = None
        profile_id = str(self.data.get("profile_id") or "")
        try:
            playing = bool(profile_id and profile_id in self.app.launch.running())
        except Exception:  # noqa: BLE001
            playing = False
        return {
            "id": self.identity["id"],
            "name": self.display_name(),
            "version": self.app.version,
            "profile": self._current_profile(),
            "playing": playing,
            "server": str(self.data.get("server") or ""),
            "invite": invite,
            "time": now_iso(),
        }

    def make_invite(self, friend_id: str, server: str, *,
                    message: str = "", profile_id: str | None = None) -> dict[str, Any]:
        friend = self._find_friend(friend_id)
        address = _normalize_server(server)
        if not address:
            raise FriendsError("Укажите адрес сервера")
        chosen = profile_id or str(self.data.get("profile_id") or "")
        if not chosen:
            profiles = self.app.profiles.list()
            if not profiles:
                raise FriendsError("Сначала создайте профиль")
            chosen = str(profiles[0].get("id"))
        profile = self.app.profiles.get(chosen)
        pack = self.app.packcode.build(chosen)
        invite = {
            "id": "inv_" + secrets.token_urlsafe(6),
            "to_id": str(friend.get("id")),
            "server": address,
            "pack_code": pack["code"],
            "profile_id": profile.get("id"),
            "profile_name": profile.get("name"),
            "profile_icon": str(profile.get("icon") or ""),
            "message": _safe_name(message, 200),
            "created_at": now_iso(),
        }
        with self._lock:
            self._outgoing = invite
            self.data["server"] = address
            self.data["profile_id"] = str(profile.get("id"))
            self._save()
        return invite

    def clear_invite(self) -> None:
        with self._lock:
            self._outgoing = None

    def dismiss_invite(self, invite_id: str) -> None:
        with self._lock:
            if invite_id:
                self._dismissed.add(str(invite_id))

    # ---------------------------------------------------------------- control
    def public(self, force: bool = False) -> dict[str, Any]:
        self.refresh(force=force)
        friends = [self._friend_public(item) for item in self.data.get("friends") or []]
        friends.sort(key=lambda item: (not item.get("online"), str(item.get("name")).casefold()))
        host = self.advertise_host()
        outgoing = None
        if self._outgoing:
            outgoing = {
                key: value for key, value in self._outgoing.items()
                if key != "pack_code"
            }
        return {
            "enabled": self.running,
            "id": self.identity["id"],
            "name": self.display_name(),
            "version": self.app.version,
            "host": host,
            "port": self.port,
            "address": f"{host}:{self.port}",
            "local_ip": self.local_ip(),
            "advertise_host": str(self.identity.get("advertise_host") or ""),
            "code": self.friend_code(),
            "server": str(self.data.get("server") or ""),
            "suggested_server": self.suggested_server(),
            "profile_id": str(self.data.get("profile_id") or ""),
            "friends": friends,
            "outgoing": outgoing,
        }

    def configure(self, payload: dict[str, Any]) -> dict[str, Any]:
        if "name" in payload:
            self.identity["name"] = _safe_name(payload.get("name"), 64)
        if "advertise_host" in payload:
            self.identity["advertise_host"] = _normalize_host(payload.get("advertise_host"))
        port_changed = False
        if "port" in payload:
            try:
                port = int(payload.get("port") or 0)
            except (TypeError, ValueError) as exc:
                raise FriendsError("Некорректный порт") from exc
            if not 0 <= port <= 65535:
                raise FriendsError("Порт должен быть от 1 до 65535")
            if port != self.port:
                self.identity["port"] = port
                port_changed = True
        enabled = payload.get("enabled")
        if enabled is not None:
            enabled = bool(enabled)
            if enabled:
                if self.running and port_changed:
                    self.stop(persist=False)
                self.start()
            else:
                self.stop(persist=True)
        elif self.running and port_changed:
            self.stop(persist=False)
            self.start()
        self._save()
        return self.public(force=True)

    # ----------------------------------------------------------------- server
    def start_if_enabled(self) -> None:
        if self.identity.get("enabled"):
            self.start()

    def start(self, port: int | None = None) -> None:
        with self._lock:
            if self._server is not None:
                return
            requested = int(port if port is not None else self.port)
            last_error: Exception | None = None
            for candidate in ([requested] if requested == 0 else list(range(requested, min(65536, requested + 10)))):
                try:
                    server = _FriendsServer(
                        ("0.0.0.0", candidate), _make_handler(self)
                    )
                except OSError as exc:
                    last_error = exc
                    continue
                server.daemon_threads = True
                self._server = server
                self.identity["port"] = int(server.server_address[1])
                self.identity["enabled"] = True
                self._thread = threading.Thread(
                    target=server.serve_forever, name="ml-friends", daemon=True
                )
                self._thread.start()
                self._save()
                return
            self.identity["enabled"] = False
            self._save()
            raise FriendsError(f"Не удалось открыть порт для друзей: {last_error}")

    def stop(self, persist: bool = False) -> None:
        with self._lock:
            server = self._server
            self._server = None
            self._thread = None
            if persist:
                self.identity["enabled"] = False
                self._save()
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # noqa: BLE001
                pass


class _FriendsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MLFriends/1"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    @property
    def service(self) -> FriendsService:
        return self.server.friends_service  # type: ignore[attr-defined]

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self) -> bool:
        header = str(self.headers.get("Authorization") or "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        return hmac.compare_digest(token, str(self.service.identity.get("token") or ""))

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise FriendsError("Слишком большое тело запроса")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise FriendsError("Некорректный JSON")
        return data

    def do_GET(self) -> None:  # noqa: N802
        if not self._authorized():
            self._send(401, {"error": "Неверный ключ друга"})
            return
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        if path == "/info":
            self._send(200, self.service.info(str(self.headers.get("X-ML-Friend") or "")))
            return
        self._send(404, {"error": "Не найдено"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            self._send(401, {"error": "Неверный ключ друга"})
            return
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        try:
            body = self._body()
            if path == "/invite":
                invite = self.service.make_invite(
                    str(body.get("to_id") or ""),
                    str(body.get("server") or ""),
                    message=str(body.get("message") or ""),
                    profile_id=str(body.get("profile_id") or "") or None,
                )
                self._send(200, {"invite": invite})
                return
            if path == "/invite/clear":
                self.service.clear_invite()
                self._send(200, {"cleared": True})
                return
            if path == "/invite/dismiss":
                self.service.dismiss_invite(str(body.get("invite_id") or ""))
                self._send(200, {"dismissed": True})
                return
            self._send(404, {"error": "Не найдено"})
        except FriendsError as exc:
            self._send(400, {"error": str(exc)})
        except Exception:  # noqa: BLE001
            self._send(400, {"error": "Некорректный запрос"})


def _make_handler(service: FriendsService) -> type[_FriendsHandler]:
    class Handler(_FriendsHandler):
        pass

    Handler.service = property(lambda self: service)  # type: ignore[assignment]
    return Handler
