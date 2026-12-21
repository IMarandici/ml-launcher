"""HTTP-сервер: локальное API и статический интерфейс."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .accounts import AuthError
from .app import App
from .archive import ArchiveError
from .net import DEFAULT_MIRROR
from .mods import ModError
from .packcode import PackCodeError
from .steam import SteamError
from .tasks import TaskCancelled, TaskSlice
from .updates import UpdateError
from .util import parse_size, read_json, safe_filename
from .paths import PathEscapeError, validate_id

STATIC_DIR = Path(__file__).with_name("static")
MAX_BODY = 512 * 1024 * 1024
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class ServerState:
    def __init__(self, app: App):
        self.app = app
        self.imports: dict[str, dict] = {}
        self.lock = threading.Lock()


def make_handler(state: ServerState) -> type[BaseHTTPRequestHandler]:
    app = state.app
    paths = app.paths

    class Handler(BaseHTTPRequestHandler):
        server_version = f"MLLauncher/{__version__}"
        protocol_version = "HTTP/1.1"

        # ------------------------------------------------------------ utils
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
            return

        def _cors_allowed(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return True
            host = self.headers.get("Host", "")
            return origin in (f"http://{host}", f"http://127.0.0.1:{self.server.server_port}",
                              f"http://localhost:{self.server.server_port}")

        def _send(self, status: int, body: bytes, content_type: str,
                  extra: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            if extra:
                for key, value in extra.items():
                    self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                # иначе клиент продолжит отправлять тело в закрытый сокет
                self.close_connection = True
                raise ApiError("Слишком большой запрос", 413)
            if length <= 0:
                return b""
            return self.rfile.read(length)

        def _drain_body(self) -> None:
            """Дочитывает тело запроса перед ранним ответом (403/413)."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self.close_connection = True
                return
            if length <= 0:
                return
            if length > MAX_BODY:
                self.close_connection = True
                return
            self.rfile.read(length)

        def _json_body(self) -> dict:
            raw = self._body()
            if not raw:
                return {}
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError as exc:
                raise ApiError("Некорректный JSON") from exc
            if not isinstance(data, dict):
                raise ApiError("Ожидался JSON-объект")
            return data

        # ----------------------------------------------------------- routes
        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_HEAD(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._dispatch("PUT")

        def do_DELETE(self) -> None:  # noqa: N802
            self._dispatch("DELETE")

        def _dispatch(self, method: str) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query)
            if not self._cors_allowed():
                self._drain_body()
                self._json(403, {"error": "forbidden"})
                return
            try:
                if path.startswith("/api/"):
                    payload = self._api(method, path, query)
                    if payload is not None:
                        self._json(200, payload)
                    return
                self._static(path)
            except ApiError as exc:
                self._json(exc.status, {"error": str(exc)})
            except KeyError as exc:
                message = exc.args[0] if exc.args else "не найдено"
                self._json(404, {"error": str(message)})
            except (ValueError, PathEscapeError) as exc:
                self._json(400, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                import traceback

                traceback.print_exc()
                self._json(500, {"error": f"{exc.__class__.__name__}: {exc}"})

        # ------------------------------------------------------------ static
        def _static(self, path: str) -> None:
            if path in ("/", ""):
                target = STATIC_DIR / "index.html"
            elif path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (STATIC_DIR / rel).resolve()
                if STATIC_DIR.resolve() not in target.parents:
                    raise ApiError("Нет доступа", 403)
            else:
                raise ApiError("Не найдено", 404)
            if not target.is_file():
                raise ApiError("Не найдено", 404)
            data = target.read_bytes()
            ctype = MIME.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            csp = (
                "default-src 'self'; img-src 'self' data: https:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self'; "
                "frame-src https://www.youtube.com https://youtube.com "
                "https://www.youtube-nocookie.com https://m.youtube.com; "
                "connect-src 'self'; base-uri 'none'; form-action 'self'"
            )
            self._send(200, data, ctype, {"Content-Security-Policy": csp})

        # --------------------------------------------------------------- api
        def _api(self, method: str, path: str, query: dict[str, list[str]]) -> Any:
            parts = [p for p in path[len("/api/"):].split("/") if p]
            raw_body = parts == ["import"] and method == "POST"
            body = (
                self._json_body()
                if method in ("POST", "PUT", "DELETE") and not raw_body
                else {}
            )
            return dispatch(self, state, method, parts, query, body)

        # -------------------------------------------------------- file send
        def send_file(self, file: Path, download: bool = False) -> None:
            if not file.is_file():
                raise ApiError("Файл не найден", 404)
            size = file.stat().st_size
            self.send_response(200)
            ctype = MIME.get(file.suffix.lower()) or "application/zip"
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            if download:
                self.send_header("Content-Disposition",
                                 f'attachment; filename="{urllib.parse.quote(file.name)}"')
            self.end_headers()
            with open(file, "rb") as fh:
                while True:
                    chunk = fh.read(1024 * 512)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

    return Handler


def dispatch(h: "BaseHTTPRequestHandler", state: ServerState, method: str,
             parts: list[str], query: dict[str, list[str]], body: dict) -> Any:
    app = state.app
    paths = app.paths

    if not parts:
        raise ApiError("Неизвестный маршрут", 404)

    # -------------------------------------------------------------- general
    if parts == ["bootstrap"] and method == "GET":
        return app.bootstrap()

    if parts == ["health"] and method == "GET":
        return {"ok": True, "root": str(paths.root), "version": app.version}

    if parts == ["i18n"] and method == "GET":
        lang = (query.get("lang") or [app.language])[0]
        return {
            "language": app.i18n.resolve(lang),
            "languages": app.i18n.available_languages(),
            "translations": app.i18n.dictionary(lang),
        }

    if parts == ["settings"] and method in ("POST", "PUT"):
        return _update_settings(app, body)

    if parts == ["network", "test"] and method in ("GET", "POST"):
        try:
            timeout = int((query.get("timeout") or ["10"])[0])
        except (TypeError, ValueError):
            timeout = 10
        overrides = None
        if method == "POST" and isinstance(body.get("network"), dict):
            overrides = _network_patch(body["network"])
        return app.http.test_sources(timeout=timeout, overrides=overrides)

    if parts == ["network", "hint"] and method in ("GET", "POST"):
        if method == "POST" and str(body.get("action") or "").strip().lower() == "dismiss":
            app.http.dismiss_mirror_hint()
        return {"suggestion": app.http.mirror_hint()}

    if parts == ["settings", "language"] and method == "POST":
        code = str(body.get("language") or "")
        lang = app.set_language(code)
        return {
            "language": lang,
            "languages": app.i18n.available_languages(),
            "translations": app.i18n.dictionary(lang),
        }

    # -------------------------------------------------------------- updates
    if parts == ["update"] and method == "GET":
        return {"update": app.updates.status()}

    if parts == ["update", "check"] and method in ("GET", "POST"):
        try:
            return {"update": app.updates.check()}
        except UpdateError as exc:
            raise ApiError(str(exc), 502) from exc

    if parts == ["update", "download"] and method == "POST":
        info = app.updates.last()
        requested = str(body.get("version") or "").strip().lstrip("vV")
        if not info or (requested and info.get("latest") != requested):
            try:
                info = app.updates.check()
            except UpdateError as exc:
                raise ApiError(str(exc), 502) from exc
        if not info.get("available"):
            raise ApiError("Обновлений нет")
        return {"task": _submit_update_download(app, info).to_dict()}

    if parts == ["update", "apply"] and method == "POST":
        try:
            result = app.updates.install()
        except UpdateError as exc:
            raise ApiError(str(exc), 409) from exc
        _schedule_exit()
        return result

    if parts == ["update", "discard"] and method == "POST":
        app.updates.discard()
        return {"discarded": True}

    # ------------------------------------------------------------- versions
    if parts == ["versions"] and method == "GET":
        include = _flag(query, "snapshots")
        try:
            return {"versions": app.minecraft.list_versions(include)}
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось получить список версий: {exc}", 502) from exc

    if parts == ["versions", "installed"] and method == "GET":
        return {"versions": app.minecraft.installed()}

    if parts == ["loaders"] and method == "GET":
        mc = (query.get("mc") or [""])[0]
        loader = (query.get("loader") or ["vanilla"])[0]
        if not mc:
            raise ApiError("Не указана версия Minecraft")
        try:
            versions = app.loaders.available(loader, mc)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось получить версии загрузчика: {exc}", 502) from exc
        extra = {}
        if loader == "forge":
            try:
                extra = app.loaders.forge_promotions(mc)
            except Exception:  # noqa: BLE001
                extra = {}
        return {"loader": loader, "mc": mc, "versions": versions, "promotions": extra}

    if parts == ["java"] and method == "GET":
        return {"runtimes": app.java.installed()}

    if parts == ["running"] and method == "GET":
        return {"running": app.launch.running()}

    if parts == ["rich-presence"] and method == "GET":
        return app.richpresence.status()

    # ---------------------------------------------------------------- steam
    if parts == ["steam"] and method == "GET":
        return {"steam": app.steam.status()}

    if parts == ["steam", "launch"] and method == "POST":
        try:
            return app.steam.launch()
        except SteamError as exc:
            raise ApiError(str(exc)) from exc

    if parts == ["pack-code", "preview"] and method == "POST":
        try:
            return app.packcode.preview(str(body.get("code") or ""))
        except PackCodeError as exc:
            raise ApiError(str(exc)) from exc

    if parts == ["pack-code", "install"] and method == "POST":
        try:
            task = _submit_pack_code(
                app,
                str(body.get("code") or ""),
                str(body.get("name") or "") or None,
            )
        except PackCodeError as exc:
            raise ApiError(str(exc)) from exc
        return {"task": task.to_dict()}

    # ------------------------------------------------------------- profiles
    if parts == ["profiles"] and method == "GET":
        return {"profiles": app.profiles.list()}

    if parts == ["profiles"] and method == "POST":
        profile = app.profiles.create(body)
        task = _submit_install(app, profile["id"])
        return {"profile": profile, "task": task.to_dict()}

    if len(parts) >= 2 and parts[0] == "profiles":
        profile_id = validate_id(parts[1], "профиль")
        action = parts[2] if len(parts) > 2 else ""
        if action == "" and method == "GET":
            profile = app.profiles.get(profile_id)
            return {
                "profile": profile,
                "installed": app.profiles.is_installed(profile),
                "ready": app.profiles.is_ready(profile),
                "mods": app.mods.list_installed(profile_id),
            }
        if action == "" and method in ("PUT", "PATCH"):
            profile = app.profiles.update(profile_id, body)
            return {"profile": profile}
        if action == "" and method == "DELETE":
            keep = _flag(query, "keep_files")
            app.profiles.delete(profile_id, keep_files=keep)
            return {"deleted": True}
        if action == "clone" and method == "POST":
            profile = app.profiles.clone(profile_id, body.get("name"))
            return {"profile": profile}
        if action == "install" and method == "POST":
            task = _submit_install(app, profile_id)
            return {"task": task.to_dict()}
        if action == "launch" and method == "POST":
            try:
                info = app.launch.launch(profile_id)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(str(exc)) from exc
            return {"launch": info}
        if action == "pack-code" and method == "GET":
            try:
                return app.packcode.build(profile_id)
            except PackCodeError as exc:
                raise ApiError(str(exc)) from exc
        if action == "steam" and len(parts) == 3 and method == "GET":
            try:
                return app.steam.profile_status(profile_id)
            except (SteamError, ValueError, OSError) as exc:
                raise ApiError(str(exc)) from exc
        if action == "steam" and len(parts) >= 4 and parts[3] == "prepare" and method == "POST":
            try:
                task = _submit_steam_prepare(app, profile_id)
            except (SteamError, ValueError, OSError) as exc:
                raise ApiError(str(exc)) from exc
            return {"task": task.to_dict()}
        if action == "stop" and method == "POST":
            return {"stopped": app.launch.stop(profile_id)}
        if action == "mods" and len(parts) == 3 and method == "GET":
            return {"mods": app.mods.list_installed(profile_id)}
        if action == "mods" and len(parts) >= 4 and parts[3] == "icons" and method == "GET":
            return {"icons": app.mods.icons(profile_id)}
        if action == "mods" and method == "DELETE":
            relative = body.get("file") or (query.get("file") or [""])[0]
            if not relative or not isinstance(relative, str):
                raise ApiError("Не указан файл")
            app.mods.remove(profile_id, relative)
            return {"removed": True}
        if action == "mods" and len(parts) >= 4 and parts[3] == "install" and method == "POST":
            provider = str(body.get("provider") or "modrinth")
            project_id = str(body.get("project_id") or "")
            if not project_id:
                raise ApiError("Не указан проект")
            kind = str(body.get("kind") or "mod")
            version_id = body.get("version_id")
            task = app.tasks.submit(
                f"mods-{provider}",
                f"{provider}: {project_id}",
                lambda t: app.mods.install(profile_id, provider, project_id,
                                          version_id=version_id, kind=kind, task=t),
            )
            return {"task": task.to_dict()}
        if action == "mods" and len(parts) >= 4 and parts[3] == "updates" and method == "GET":
            try:
                return app.mods.check_updates(profile_id)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(f"Не удалось проверить обновления: {exc}", 502) from exc
        if action == "mods" and len(parts) >= 4 and parts[3] == "update" and method == "POST":
            relative = str(body.get("file") or "")
            if not relative:
                raise ApiError("Не указан файл")
            active = app.tasks.find_active(
                "mods-update", lambda task: task.meta.get("file") == relative
            )
            if active is not None:
                return {"task": active.to_dict()}
            name = str(body.get("name") or relative)
            task = app.tasks.submit(
                "mods-update",
                f"Обновление: {name}",
                lambda t: app.mods.update(profile_id, relative, task=t),
                meta={"profile_id": profile_id, "file": relative},
            )
            return {"task": task.to_dict()}
        if action == "mods" and len(parts) >= 4 and parts[3] == "update-all" and method == "POST":
            active = app.tasks.find_active(
                "mods-update", lambda task: task.meta.get("profile_id") == profile_id
                and task.meta.get("all")
            )
            if active is not None:
                return {"task": active.to_dict()}
            task = app.tasks.submit(
                "mods-update",
                "Обновление файлов профиля",
                lambda t: app.mods.update_all(profile_id, task=t),
                meta={"profile_id": profile_id, "all": True},
            )
            return {"task": task.to_dict()}
        if action == "export" and method == "POST":
            include_saves = bool(body.get("include_saves"))
            filename = body.get("filename")
            export_format = str(body.get("format") or "zip").strip().lower()
            if export_format == "mrpack":
                runner = lambda t: app.archive.export_mrpack(  # noqa: E731
                    profile_id, include_saves=include_saves, filename=filename, task=t
                )
            else:
                runner = lambda t: app.archive.export(  # noqa: E731
                    profile_id, include_saves=include_saves, filename=filename, task=t
                )
            task = app.tasks.submit("export", f"Экспорт: {profile_id}", runner)
            return {"task": task.to_dict()}
        if action == "logs" and method == "GET":
            lines = int((query.get("lines") or ["200"])[0])
            return {"log": _profile_log(app, profile_id, lines)}

    # -------------------------------------------------------------- mods
    if parts == ["mods", "search"] and method == "GET":
        provider = (query.get("provider") or ["modrinth"])[0]
        kind = (query.get("kind") or ["mod"])[0]
        mc = (query.get("mc") or [""])[0]
        loader = (query.get("loader") or ["vanilla"])[0]
        search = (query.get("q") or [""])[0]
        offset = int((query.get("offset") or ["0"])[0])
        limit = int((query.get("limit") or ["20"])[0])
        sort = (query.get("sort") or ["relevance"])[0]
        category = (query.get("category") or [""])[0]
        try:
            return app.mods.search(provider, search, kind=kind, mc=mc, loader=loader,
                                   offset=offset, limit=limit, sort=sort, category=category)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(str(exc), 502) from exc

    if parts == ["mods", "categories"] and method == "GET":
        kind = (query.get("kind") or ["mod"])[0]
        return {"kind": kind, "categories": app.mods.categories(kind)}

    if len(parts) == 4 and parts[0] == "mods" and parts[3] == "versions" and method == "GET":
        provider = parts[1].lower()
        project_id = parts[2]
        if provider not in ("modrinth", "curseforge"):
            raise ApiError("Неизвестный источник", 400)
        try:
            limit = int((query.get("limit") or ["40"])[0])
        except ValueError:
            limit = 40
        try:
            return app.mods.project_versions(
                provider,
                project_id,
                kind=(query.get("kind") or ["mod"])[0],
                mc=(query.get("mc") or [""])[0],
                loader=(query.get("loader") or ["vanilla"])[0],
                compatible=_flag(query, "compatible"),
                limit=limit,
            )
        except ModError as exc:
            raise ApiError(str(exc), 400) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось получить версии проекта: {exc}", 502) from exc

    if len(parts) == 3 and parts[0] == "packs" and method == "GET":
        provider = parts[1].lower()
        project_id = parts[2]
        if provider not in ("modrinth", "curseforge"):
            raise ApiError("Неизвестный источник", 400)
        try:
            return {"pack": app.mods.pack_details(provider, project_id)}
        except ModError as exc:
            raise ApiError(str(exc), 400) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось получить сборку: {exc}", 502) from exc

    # ------------------------------------------------------------- accounts
    if parts == ["accounts"] and method == "GET":
        return {"accounts": app.accounts.list_public()}

    if parts == ["accounts", "offline"] and method == "POST":
        account = app.accounts.add_offline(body.get("username"))
        return {"account": {"id": account["id"], "username": account["username"],
                            "uuid": account["uuid"], "type": "offline"},
                "accounts": app.accounts.list_public()}

    if parts == ["accounts", "microsoft"] and method == "POST":
        device = app.accounts.start_device_flow()

        def run(task: Any) -> dict:
            return app.accounts.poll_device_flow(device, task)

        task = app.tasks.submit("auth", "Вход Microsoft", run)
        return {
            "user_code": device["user_code"],
            "verification_uri": device["verification_uri"],
            "expires_in": device["expires_in"],
            "task": task.to_dict(),
        }

    if len(parts) >= 3 and parts[0] == "accounts" and parts[2] in ("avatar", "skin", "cape") and method == "GET":
        account = app.accounts.get(parts[1])
        if not account:
            raise ApiError("Аккаунт не найден", 404)
        if parts[2] == "avatar":
            image = app.accounts.avatar(account)
        else:
            image = getattr(app.accounts, parts[2])(account)
        if not image:
            raise ApiError("Текстура скина недоступна", 404)
        h.send_response(200)
        h.send_header("Content-Type", "image/jpeg" if image.startswith(b"\xff\xd8") else "image/png")
        h.send_header("Content-Length", str(len(image)))
        h.send_header("Cache-Control", "public, max-age=3600")
        h.send_header("X-Content-Type-Options", "nosniff")
        h.end_headers()
        try:
            h.wfile.write(image)
        except (BrokenPipeError, ConnectionResetError):
            pass
        return None

    if len(parts) == 3 and parts[0] == "accounts" and method == "GET" and parts[2] == "capes":
        account = app.accounts.get(parts[1])
        if not account:
            raise ApiError("Аккаунт не найден", 404)
        try:
            return {"capes": app.accounts.capes(account)}
        except AuthError as exc:
            raise ApiError(str(exc), 400) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось получить плащи: {exc}", 502) from exc

    if len(parts) == 3 and parts[0] == "accounts" and method == "POST" and parts[2] == "skin":
        account = app.accounts.get(parts[1])
        if not account:
            raise ApiError("Аккаунт не найден", 404)
        raw = str(body.get("image") or "")
        if raw.startswith("data:"):
            raw = raw.split(",", 1)[-1]
        try:
            image = base64.b64decode(raw, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ApiError("Некорректный файл скина") from exc
        if len(image) > 2 * 1024 * 1024:
            raise ApiError("Скин больше 2 МБ")
        try:
            return app.accounts.set_skin(account, image, str(body.get("variant") or "classic"))
        except (AuthError, ValueError) as exc:
            raise ApiError(str(exc), 400) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось сменить скин: {exc}", 502) from exc

    if len(parts) == 3 and parts[0] == "accounts" and method == "POST" and parts[2] == "cape":
        account = app.accounts.get(parts[1])
        if not account:
            raise ApiError("Аккаунт не найден", 404)
        cape_id = body.get("cape_id")
        try:
            return app.accounts.set_cape(account, str(cape_id) if cape_id else None)
        except AuthError as exc:
            raise ApiError(str(exc), 400) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"Не удалось сменить плащ: {exc}", 502) from exc

    if len(parts) >= 2 and parts[0] == "accounts":
        account_id = parts[1]
        if len(parts) >= 3 and parts[2] == "select" and method == "POST":
            if not app.accounts.get(account_id):
                raise ApiError("Аккаунт не найден", 404)
            app.accounts.select(account_id)
            return {"accounts": app.accounts.list_public()}
        if method == "DELETE":
            app.accounts.remove(account_id)
            return {"accounts": app.accounts.list_public()}

    # -------------------------------------------------------------- archive
    if parts == ["import"] and method == "POST":
        filename = h.headers.get("X-Filename") or "import.zip"
        raw = h._body()
        if not raw:
            raise ApiError("Пустой архив")
        safe = safe_filename(filename, "import.zip")
        if not safe.lower().endswith((".zip", ".mrpack")):
            safe += ".zip"
        target = paths.join(paths.temp, f"import-{os.urandom(4).hex()}-{safe}")
        target.write_bytes(raw)
        # Разбор архива и установка идут в задаче: интерфейс сразу видит
        # прогресс, а не ждёт ответа HTTP.
        task = _submit_archive_import(app, target, safe)
        return {"task": task.to_dict()}

    if parts == ["import", "modrinth"] and method == "POST":
        reference = str(
            body.get("url") or body.get("slug") or body.get("reference") or ""
        ).strip()
        if not reference:
            raise ApiError("Укажите ссылку на сборку Modrinth")
        version_id = str(body.get("version_id") or "").strip() or None
        task = _submit_modrinth_import(app, reference, version_id)
        return {"task": task.to_dict()}

    if parts == ["import", "curseforge"] and method == "POST":
        project_id = str(body.get("project_id") or "").strip()
        if not project_id.isdigit():
            raise ApiError("Некорректный id сборки CurseForge")
        file_id = str(body.get("file_id") or "").strip() or None
        task = _submit_curseforge_import(app, project_id, file_id)
        return {"task": task.to_dict()}

    if parts == ["export", "download"] and method == "GET":
        name = (query.get("file") or [""])[0]
        if not name:
            raise ApiError("Не указан файл")
        file = paths.export_file(name)
        h.send_file(file, download=True)
        return None

    if parts == ["exports"] and method == "GET":
        items = []
        if paths.exports.is_dir():
            archives = [
                file for file in paths.exports.iterdir()
                if file.is_file() and file.suffix.lower() in (".zip", ".mrpack")
            ]
            for file in sorted(archives, key=lambda p: p.stat().st_mtime, reverse=True):
                stat = file.stat()
                items.append({
                    "file": file.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "format": "mrpack" if file.suffix.lower() == ".mrpack" else "zip",
                })
        return {"exports": items}

    if parts == ["folder"] and method == "POST":
        profile_id = str(body.get("profile") or "")
        if profile_id:
            directory = app.profiles.directory(profile_id)
        else:
            target = str(body.get("path") or "")
            directory = paths.ensure(paths.root if not target else paths.root / target)
        if not directory.exists():
            raise ApiError("Папка не найдена", 404)
        _open_folder(directory)
        return {"opened": True}

    # --------------------------------------------------------------- tasks
    if parts == ["tasks"] and method == "GET":
        return {"tasks": app.tasks.list()}

    if len(parts) >= 2 and parts[0] == "tasks":
        task = app.tasks.get(parts[1])
        if not task:
            raise ApiError("Задача не найдена", 404)
        if len(parts) >= 3 and parts[2] == "cancel" and method == "POST":
            return {"cancelled": app.tasks.cancel(parts[1])}
        return {"task": task.to_dict()}

    raise ApiError(f"Неизвестный маршрут: {method} /api/{'/'.join(parts)}", 404)


# ---------------------------------------------------------------- helpers
def _flag(query: dict[str, list[str]], name: str) -> bool:
    value = (query.get(name) or ["0"])[0].lower()
    return value in ("1", "true", "yes", "on")


def _submit_steam_prepare(app: App, profile_id: str):
    profile = app.profiles.get(profile_id)
    active = app.tasks.find_active(
        "steam-prepare", lambda task: task.meta.get("profile_id") == profile_id
    )
    if active is not None:
        return active

    def run(task: Any) -> dict:
        return app.steam.prepare(profile_id, task)

    return app.tasks.submit(
        "steam-prepare", f"e4steam: {profile.get('name') or profile_id}", run,
        meta={"profile_id": profile_id},
    )


def _submit_pack_code(app: App, code: str, name: str | None = None):
    preview = app.packcode.preview(code)
    manifest = preview.get("manifest") or {}
    label = name or str(manifest.get("name") or "Сборка друга")

    def run(task: Any) -> dict:
        return app.packcode.install(code, task, name=name)

    return app.tasks.submit(
        "pack-code", f"Сборка: {label}", run,
        meta={"pack_name": label, "mods": int(manifest.get("mods") or 0)},
    )


def _submit_install(app: App, profile_id: str):
    # Повторный клик «Установить» не должен запускать вторую установку того же
    # профиля: две задачи писали бы одни и те же файлы.
    active = app.tasks.find_active(
        "install", lambda task: task.meta.get("profile_id") == profile_id
    )
    if active is not None:
        return active

    def run(task: Any) -> dict:
        task.progress(1, stage="profile.install")
        result = app.profiles.install(profile_id, task)
        restored = app.archive.restore_mods(profile_id, task)
        result["restored"] = restored
        return result

    profile = app.profiles.get(profile_id)
    return app.tasks.submit(
        "install", f"Установка: {profile.get('name')}", run,
        meta={"profile_id": profile_id},
    )


def _submit_import(app: App, profile: dict, target: Path) -> Any:
    """Устаревший путь: оставлен для совместимости с тестами."""
    def run(task: Any) -> dict:
        task.progress(2, stage="import.install")
        app.profiles.install(profile["id"], task)
        restored = app.archive.restore_mods(profile["id"], task)
        target.unlink(missing_ok=True)
        return {"profile_id": profile["id"], "restored": restored}

    return app.tasks.submit("import", f"Импорт: {profile.get('name')}", run)


def _apply_pack_icon(app: App, profile_id: str | None, icon: str) -> None:
    """Профиль наследует иконку установленной сборки."""
    if not profile_id or not icon:
        return
    try:
        app.profiles.update(profile_id, {"icon": icon})
    except Exception:  # noqa: BLE001
        # Иконка не критична: установка уже завершена.
        pass


def _finish_archive_import(app: App, task: Any, target: Path, result: dict) -> dict:
    """Установка версии/загрузчика и восстановление файлов после разбора архива."""
    profile = result["profile"]
    task.progress(56, stage="import.install", detail=profile.get("name") or "")
    try:
        app.profiles.install(profile["id"], TaskSlice(task, 56, 96))
        restored = app.archive.restore_mods(profile["id"], TaskSlice(task, 96, 99))
    except TaskCancelled:
        # Отменённый импорт не должен оставлять полуустановленный профиль.
        app.profiles.delete(profile["id"], keep_files=False)
        raise
    target.unlink(missing_ok=True)
    task.progress(100, stage="import.done", detail=profile.get("name") or "")
    return {
        "profile_id": profile["id"],
        "profile_name": profile.get("name"),
        "restored": restored,
        "format": result.get("format", "mlpack"),
    }


def _run_archive_import(app: App, task: Any, target: Path) -> dict:
    """Разбор архива, установка версии/загрузчика и восстановление файлов."""
    result = app.archive.import_archive(target, task=TaskSlice(task, 2, 55))
    return _finish_archive_import(app, task, target, result)


def _submit_archive_import(app: App, target: Path, label: str) -> Any:
    def run(task: Any) -> dict:
        task.progress(1, stage="import.extract", detail=label)
        try:
            return _run_archive_import(app, task, target)
        except TaskCancelled:
            target.unlink(missing_ok=True)
            raise
        except Exception:
            target.unlink(missing_ok=True)
            raise

    return app.tasks.submit("import", f"Импорт: {label}", run, meta={"archive": target.name})


def _submit_curseforge_import(app: App, project_id: str, file_id: str | None = None) -> Any:
    key = f"{project_id}:{file_id or ''}"
    active = app.tasks.find_active(
        "import", lambda task: task.meta.get("curseforge") == key
    )
    if active is not None:
        return active

    def run(task: Any) -> dict:
        task.progress(1, stage="import.resolve", detail=f"CurseForge {project_id}")
        icon = app.mods.project_icon("curseforge", project_id)
        info = app.archive.curseforge_pack_file(project_id, file_id)
        url = info.get("downloadUrl")
        if not url:
            raise ArchiveError(
                "CurseForge запретил стороннее скачивание сборки: "
                "автор отключил прямые загрузки"
            )
        filename = safe_filename(info.get("fileName") or f"{project_id}.zip")
        if not filename.lower().endswith(".zip"):
            filename += ".zip"
        target = app.paths.join(app.paths.temp, f"import-{os.urandom(4).hex()}-{filename}")

        def progress(done: int, total: int) -> None:
            if total:
                task.progress(
                    2 + 8 * done / total,
                    stage="import.download_pack",
                    detail=f"{done // 1024} / {total // 1024} КБ",
                )

        try:
            app.http.download(
                url, target,
                sha1=app.archive._cf_sha1(info),
                size=info.get("fileLength"),
                progress=progress,
                guard=task.check_cancelled,
            )
            task.check_cancelled()
            result = app.archive.import_curseforge(target, task=TaskSlice(task, 10, 55))
            finished = _finish_archive_import(app, task, target, result)
            _apply_pack_icon(app, finished.get("profile_id"), icon)
            if icon:
                finished["icon"] = icon
            return finished
        except TaskCancelled:
            target.unlink(missing_ok=True)
            raise
        except Exception:
            target.unlink(missing_ok=True)
            raise

    title = f"Импорт CurseForge: {project_id}"
    return app.tasks.submit("import", title, run, meta={"curseforge": key})


def _submit_modrinth_import(app: App, reference: str, version_id: str | None = None) -> Any:
    version_id = str(version_id or "").strip() or None
    active = app.tasks.find_active(
        "import",
        lambda task: task.meta.get("reference") == reference
        and task.meta.get("version_id") == (version_id or ""),
    )
    if active is not None:
        return active

    def run(task: Any) -> dict:
        task.progress(1, stage="import.resolve", detail=reference)
        # Старые тесты и подмены ждут вызов с одним аргументом.
        if version_id:
            found = app.archive.modrinth_pack_url(reference, version_id)
        else:
            found = app.archive.modrinth_pack_url(reference)
        task.check_cancelled()
        safe = safe_filename(found.get("filename") or "pack.mrpack", "pack.mrpack")
        if not safe.lower().endswith(".mrpack"):
            safe += ".mrpack"
        target = app.paths.join(app.paths.temp, f"import-{os.urandom(4).hex()}-{safe}")

        def progress(done: int, total: int) -> None:
            if total:
                task.progress(
                    2 + 8 * done / total,
                    stage="import.download_pack",
                    detail=f"{done // 1024} / {total // 1024} КБ",
                )

        try:
            app.http.download(
                found["url"], target,
                sha1=found.get("sha1"), size=found.get("size"),
                progress=progress, guard=task.check_cancelled,
            )
            task.check_cancelled()
            result = _run_archive_import(app, task, target)
            _apply_pack_icon(app, result.get("profile_id"), found.get("icon") or "")
        except TaskCancelled:
            target.unlink(missing_ok=True)
            raise
        except Exception:
            target.unlink(missing_ok=True)
            raise
        result["pack"] = {
            "title": found.get("title") or result.get("profile_name"),
            "version": found.get("version") or "",
            "icon": found.get("icon") or "",
        }
        return result

    title = f"Импорт Modrinth: {reference}"
    if len(title) > 80:
        title = title[:77] + "…"
    return app.tasks.submit(
        "import", title, run,
        meta={"reference": reference, "version_id": version_id or ""},
    )


def _submit_update_download(app: App, info: dict | None = None) -> Any:
    active = app.tasks.find_active("update")
    if active is not None:
        return active

    latest = str((info or {}).get("latest") or "")

    def run(task: Any) -> dict:
        task.progress(1, stage="update.start")
        return app.updates.download(task, info=info)

    return app.tasks.submit(
        "update", f"Обновление: {latest}".strip(), run, meta={"latest": latest}
    )


def _schedule_exit(delay: float = 1.0) -> None:
    """Закрывает лаунчер после ответа, чтобы скрипт обновления заменил exe."""
    def stop() -> None:
        time.sleep(delay)
        os._exit(0)

    threading.Thread(target=stop, daemon=True, name="ml-update-exit").start()


def _network_patch(network: dict) -> dict:
    """Валидирует сетевые настройки; используется и сохранением, и проверкой."""
    patch = {}
    if "download_source" in network:
        mode = str(network["download_source"] or "official").strip().lower()
        if mode not in ("auto", "official", "mirror"):
            raise ApiError("Неизвестный источник загрузок")
        patch["download_source"] = mode
    if "mirror" in network:
        value = str(network["mirror"] or "").strip() or DEFAULT_MIRROR
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ApiError("Зеркало должно быть http(s)-адресом")
        patch["mirror"] = value.rstrip("/")
    if "proxy" in network:
        proxy = str(network["proxy"] or "").strip()
        if proxy:
            parsed = urllib.parse.urlsplit(proxy)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ApiError("Прокси должен быть http(s)-адресом")
        patch["proxy"] = proxy
    return patch


def _update_settings(app: App, body: dict) -> dict:
    allowed: dict[str, Any] = {}
    if "language" in body:
        allowed["language"] = app.set_language(str(body["language"]))
    if "memory" in body and isinstance(body["memory"], dict):
        memory = body["memory"]
        patch = {}
        for key in ("xms", "xmx"):
            if key in memory:
                patch[key] = parse_size(str(memory[key]), "4G" if key == "xmx" else "2G")
        if "jvm_args" in memory:
            patch["jvm_args"] = str(memory["jvm_args"])[:2000]
        if patch:
            app.config.patch_section("memory", patch)
    if "window" in body and isinstance(body["window"], dict):
        try:
            width = max(0, min(int(body["window"].get("width") or 0), 10000))
            height = max(0, min(int(body["window"].get("height") or 0), 10000))
            app.config.patch_section("window", {"width": width, "height": height})
        except (TypeError, ValueError) as exc:
            raise ApiError("Некорректное разрешение окна") from exc
    if "curseforge_api_key" in body:
        app.config.set("curseforge_api_key", str(body["curseforge_api_key"] or "").strip())
    if "microsoft_client_id" in body:
        app.config.set("microsoft_client_id", str(body["microsoft_client_id"] or "").strip())
    if "discord" in body and isinstance(body["discord"], dict):
        incoming = body["discord"]
        patch: dict[str, Any] = {}
        if "enabled" in incoming:
            patch["enabled"] = bool(incoming.get("enabled"))
        if "client_id" in incoming:
            client_id = str(incoming.get("client_id") or "").strip()
            if client_id and not re.fullmatch(r"\d{15,25}", client_id):
                raise ApiError("Application ID Discord должен состоять из цифр")
            patch["client_id"] = client_id
        if "large_image" in incoming:
            large_image = str(incoming.get("large_image") or "").strip()[:64]
            if large_image and not re.fullmatch(r"[A-Za-z0-9_-]+", large_image):
                raise ApiError("Ключ картинки Discord: только буквы, цифры, _ и -")
            patch["large_image"] = large_image
        if patch:
            app.config.patch_section("discord", patch)
    if "java_path" in body:
        value = str(body["java_path"] or "").strip()
        if value:
            app.paths.ensure(value)
        app.config.set("java_path", value)
    if "ui" in body and isinstance(body["ui"], dict):
        if "glass" in body["ui"]:
            app.config.patch_section("ui", {"glass": bool(body["ui"]["glass"])})
        if "palette" in body["ui"]:
            palette = str(body["ui"]["palette"] or "").strip().lower()
            if palette in {
                "emerald", "ocean", "violet", "rose", "amber",
                "sunset", "crimson", "slate", "custom",
            }:
                app.config.patch_section("ui", {"palette": palette})
        if "accent" in body["ui"]:
            accent = str(body["ui"]["accent"] or "").strip()
            if re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
                app.config.patch_section("ui", {"accent": accent.lower()})
        for key in ("accent_left", "accent_right"):
            if key in body["ui"]:
                value = str(body["ui"][key] or "").strip()
                if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    app.config.patch_section("ui", {key: value.lower()})

    if "downloads" in body and isinstance(body["downloads"], dict):
        downloads = body["downloads"]
        patch = {}
        if "concurrency" in downloads:
            patch["concurrency"] = max(1, min(int(downloads["concurrency"]), 16))
        if "retries" in downloads:
            patch["retries"] = max(1, min(int(downloads["retries"]), 6))
        if patch:
            app.config.patch_section("downloads", patch)
            app.http.retries = int(app.config.get("downloads", {}).get("retries", 3) or 3)
    if "network" in body and isinstance(body["network"], dict):
        patch = _network_patch(body["network"])
        if patch:
            app.config.patch_section("network", patch)
            app.http.reload_network()
    if "updates" in body and isinstance(body["updates"], dict):
        incoming = body["updates"]
        patch: dict[str, Any] = {}
        if "repo" in incoming:
            repo = str(incoming.get("repo") or "").strip().strip("/")
            if repo and not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
                raise ApiError("Репозиторий должен быть в формате владелец/имя")
            patch["repo"] = repo
        if "token" in incoming:
            patch["token"] = str(incoming.get("token") or "").strip()[:400]
        if "auto_check" in incoming:
            patch["auto_check"] = bool(incoming.get("auto_check"))
        if patch:
            app.config.patch_section("updates", patch)
    if body.get("reload_i18n"):
        app.i18n.reload()
    # Язык, Application ID и ключ картинки влияют на текст и подключение.
    app.richpresence.refresh_config()
    return {
        "config": app.config.public(),
        "language": app.language,
        "languages": app.i18n.available_languages(),
        "translations": app.i18n.dictionary(app.language),
    }


def _profile_log(app: App, profile_id: str, lines: int) -> str:
    log_dir = app.paths.profile_dir(profile_id) / "logs"
    if not log_dir.is_dir():
        return ""
    files = sorted((f for f in log_dir.glob("launcher-*.log")), key=lambda f: f.stat().st_mtime)
    if not files:
        return ""
    content = files[-1].read_text("utf-8", "replace").splitlines()
    return "\n".join(content[-max(1, min(lines, 2000)):])


def _open_folder(directory: Path) -> None:
    try:
        if os.name == "nt":
            os.startfile(str(directory))  # type: ignore[attr-defined]
        elif os.uname().sysname == "Darwin":
            import subprocess

            subprocess.Popen(["open", str(directory)])
        else:
            import subprocess

            subprocess.Popen(["xdg-open", str(directory)])
    except OSError:
        pass


def start_server(app: App, *, port: int = 0,
                 on_ready: Callable[[str], None] | None = None) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    """Поднимает сервер в фоновом потоке (для встроенного окна)."""
    state = ServerState(app)
    handler = make_handler(state)
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_port}/"
    if on_ready:
        on_ready(url)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.3},
        daemon=True,
        name="ml-http",
    )
    thread.start()
    return server, thread, url


def serve(app: App, *, port: int = 0, open_browser: bool = True,
          on_ready: Callable[[str], None] | None = None) -> ThreadingHTTPServer:
    state = ServerState(app)
    handler = make_handler(state)
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_port}/"
    if on_ready:
        on_ready(url)
    if open_browser:
        threading.Thread(target=lambda: (_sleep(0.4), webbrowser.open(url)), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.3)
    finally:
        server.server_close()
    return server


def _sleep(seconds: float) -> None:
    import time

    time.sleep(seconds)
