"""Аккаунты: offline и Microsoft (OAuth2 device code -> Xbox Live -> XSTS -> Minecraft)."""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.parse
from typing import Any

from .util import atomic_write, new_id, offline_uuid

DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
SCOPE = "XboxLive.signin offline_access"
XBL_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"
MC_LOGIN_URL = "https://api.minecraftservices.com/authentication/login_with_xbox"
MC_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"
MC_SKINS_URL = "https://api.minecraftservices.com/minecraft/profile/skins"
MC_CAPES_ACTIVE_URL = "https://api.minecraftservices.com/minecraft/profile/capes/active"

NICK_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
AVATAR_TTL = 24 * 60 * 60
AVATAR_MAX_BYTES = 2 * 1024 * 1024
TEXTURE_MAX_BYTES = 2 * 1024 * 1024
TEXTURE_CACHE_VERSION = 2
MOJANG_PROFILE_URL = "https://sessionserver.mojang.com/session/minecraft/profile/{uuid}"

# Публичный client_id (приложение PrismLauncher, open source). Можно указать
# собственное приложение Azure в настройках лаунчера — поле «Client ID».
DEFAULT_CLIENT_ID = "c36a9fb6-4f2a-41ff-90bd-ae7cc92031eb"

XSTS_ERRORS = {
    "2148916233": "У аккаунта Microsoft нет профиля Xbox. Создайте его на xbox.com.",
    "2148916235": "Xbox Live недоступен в регионе аккаунта.",
    "2148916238": "Аккаунт несовершеннолетний: нужен семейный аккаунт Microsoft.",
    "2148916227": "Аккаунт заблокирован в Xbox Live.",
}


class AuthError(RuntimeError):
    pass


def guest_account() -> dict:
    return {
        "id": "offline-guest",
        "type": "offline",
        "username": "Player",
        "uuid": offline_uuid("Player"),
        "access_token": "0",
        "expires_at": 0,
    }


class AccountService:
    def __init__(self, app: Any):
        self.app = app
        self.config = app.config

    # --------------------------------------------------------------- offline
    def add_offline(self, username: str) -> dict:
        username = str(username or "").strip()
        if not NICK_RE.match(username):
            raise ValueError("Ник: 3–16 символов, латиница, цифры и подчёркивание")
        accounts = self.config.accounts
        for item in accounts:
            if item.get("type") == "offline" and item.get("username", "").lower() == username.lower():
                self.select(item["id"])
                return item
        account = {
            "id": "offline-" + new_id(""),
            "type": "offline",
            "username": username,
            "uuid": offline_uuid(username),
            "access_token": "0",
            "expires_at": 0,
        }
        accounts.append(account)
        self.config.save_accounts(accounts)
        self.select(account["id"])
        return account

    def select(self, account_id: str) -> None:
        self.config.set("selected_account", account_id)

    def list_public(self) -> list[dict]:
        selected = self.config.get("selected_account")
        result = []
        for acc in self.config.accounts:
            result.append({
                "id": acc.get("id"),
                "type": acc.get("type"),
                "username": acc.get("username"),
                "uuid": acc.get("uuid"),
                "expires_at": acc.get("expires_at"),
                "selected": acc.get("id") == selected,
            })
        return result

    def get(self, account_id: str) -> dict | None:
        for acc in self.config.accounts:
            if acc.get("id") == account_id:
                return acc
        return None

    def active_account(self) -> dict:
        selected = self.config.get("selected_account")
        account = self.get(selected) if selected else None
        if account is None:
            accounts = self.config.accounts
            account = accounts[0] if accounts else None
        if account is None:
            return guest_account()
        return account

    def remove(self, account_id: str) -> None:
        accounts = [a for a in self.config.accounts if a.get("id") != account_id]
        self.config.save_accounts(accounts)
        if self.config.get("selected_account") == account_id:
            self.config.set("selected_account", accounts[0]["id"] if accounts else None)

    # --------------------------------------------------------------- avatars
    def avatar(self, account: dict) -> bytes | None:
        """Возвращает PNG-миниатюру лица скина, кэшируя её внутри ROOT_DIR.

        Источники — публичные рендеры mc-heads.net и Crafatar. Если скин
        недоступен (например, у случайного offline-UUID), возвращается None,
        и интерфейс показывает первую букву ника.
        """
        raw_uuid = str(account.get("uuid") or "").replace("-", "")
        uuid = raw_uuid if re.fullmatch(r"[0-9a-fA-F]{32}", raw_uuid) else ""
        username = str(account.get("username") or "").strip()
        key = uuid or re.sub(r"[^A-Za-z0-9_-]+", "_", str(account.get("id") or "account"))[:64]
        cache = self.app.paths.avatars / f"{key or 'account'}.png"

        cached: bytes | None = None
        if cache.is_file():
            try:
                cached = cache.read_bytes()
                if time.time() - cache.stat().st_mtime < AVATAR_TTL:
                    return cached
            except OSError:
                cached = None

        urls: list[str] = []
        if uuid:
            dashed = self._dashed_uuid(uuid)
            urls.append(f"https://mc-heads.net/avatar/{dashed}/64")
            urls.append(f"https://crafatar.com/avatars/{dashed}?size=64&overlay")
        if NICK_RE.match(username):
            urls.append(f"https://mc-heads.net/avatar/{urllib.parse.quote(username)}/64")

        for url in urls:
            try:
                data = self.app.http.request("GET", url, timeout=8, retries=1)
            except Exception:  # noqa: BLE001
                continue
            if not self._is_avatar(data):
                continue
            try:
                atomic_write(cache, data)
            except OSError:
                pass
            return data
        return cached

    @staticmethod
    def _is_avatar(data: bytes) -> bool:
        if not data or len(data) < 100 or len(data) > AVATAR_MAX_BYTES:
            return False
        return data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8")

    # -------------------------------------------------------------- skin/cape
    def skin(self, account: dict) -> bytes | None:
        """Полная PNG-текстура скина для 3D-предпросмотра."""
        return self._texture(account, "skin")

    def cape(self, account: dict) -> bytes | None:
        """PNG-текстура плаща, если у аккаунта он есть."""
        return self._texture(account, "cape")

    def _texture_paths(self, account: dict, kind: str) -> tuple[Any, Any]:
        raw_uuid = str(account.get("uuid") or "").replace("-", "")
        uuid = raw_uuid if re.fullmatch(r"[0-9a-fA-F]{32}", raw_uuid) else ""
        key = uuid or re.sub(r"[^A-Za-z0-9_-]+", "_", str(account.get("id") or "account"))[:64]
        folder = self.app.paths.skins if kind == "skin" else self.app.paths.capes
        cache = folder / f"{key or 'account'}.png"
        marker = folder / f"{key or 'account'}.v{TEXTURE_CACHE_VERSION}.none"
        return cache, marker

    def invalidate_textures(self, account: dict, *kinds: str) -> None:
        targets = kinds or ("skin", "cape", "avatar")
        for kind in targets:
            if kind == "avatar":
                raw_uuid = str(account.get("uuid") or "").replace("-", "")
                uuid = raw_uuid if re.fullmatch(r"[0-9a-fA-F]{32}", raw_uuid) else ""
                key = uuid or re.sub(
                    r"[^A-Za-z0-9_-]+", "_", str(account.get("id") or "account")
                )[:64]
                path = self.app.paths.avatars / f"{key or 'account'}.png"
                path.unlink(missing_ok=True)
                continue
            cache, marker = self._texture_paths(account, kind)
            cache.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)

    def _texture(self, account: dict, kind: str) -> bytes | None:
        raw_uuid = str(account.get("uuid") or "").replace("-", "")
        uuid = raw_uuid if re.fullmatch(r"[0-9a-fA-F]{32}", raw_uuid) else ""
        username = str(account.get("username") or "").strip()
        cache, marker = self._texture_paths(account, kind)

        cached: bytes | None = None
        if cache.is_file():
            try:
                cached = cache.read_bytes()
                if time.time() - cache.stat().st_mtime < AVATAR_TTL:
                    return cached
            except OSError:
                cached = None

        # Недавняя неудача: не дёргаем сеть на каждый рендер страницы.
        if marker.is_file():
            try:
                if time.time() - marker.stat().st_mtime < AVATAR_TTL:
                    return cached
            except OSError:
                pass

        urls: list[str] = []
        if uuid:
            mojang = self._mojang_texture_url(uuid, kind)
            if mojang:
                urls.append(mojang)
            dashed = self._dashed_uuid(uuid)
            if kind == "skin":
                urls.append(f"https://mc-heads.net/skin/{dashed}")
                urls.append(f"https://crafatar.com/skins/{dashed}")
            else:
                urls.append(f"https://mc-heads.net/cape/{dashed}")
                urls.append(f"https://crafatar.com/capes/{dashed}")
        if NICK_RE.match(username):
            urls.append(f"https://mc-heads.net/{kind}/{urllib.parse.quote(username)}")

        for url in urls:
            try:
                data = self.app.http.request("GET", url, timeout=8, retries=1)
            except Exception:  # noqa: BLE001
                continue
            if not self._is_texture(data, kind):
                continue
            try:
                atomic_write(cache, data)
                marker.unlink(missing_ok=True)
            except OSError:
                pass
            return data

        try:
            atomic_write(marker, b"missing")
        except OSError:
            pass
        return cached

    def _mojang_texture_url(self, uuid: str, kind: str) -> str | None:
        """URL текстуры из официального профиля Mojang (включая плащ)."""
        try:
            data = self.app.http.get_json(MOJANG_PROFILE_URL.format(uuid=uuid.lower()), timeout=8)
        except Exception:  # noqa: BLE001
            return None
        properties = data.get("properties") if isinstance(data, dict) else None
        if not isinstance(properties, list):
            return None
        for prop in properties:
            if not isinstance(prop, dict) or prop.get("name") != "textures":
                continue
            try:
                payload = json.loads(base64.b64decode(str(prop.get("value") or "")))
            except Exception:  # noqa: BLE001
                continue
            textures = payload.get("textures") if isinstance(payload, dict) else None
            if not isinstance(textures, dict):
                continue
            entry = textures.get("CAPE" if kind == "cape" else "SKIN")
            if not isinstance(entry, dict):
                continue
            url = entry.get("url")
            if not isinstance(url, str):
                continue
            if url.startswith("http://textures.minecraft.net/"):
                url = "https://" + url[len("http://"):]
            if url.startswith("https://"):
                return url
        return None

    @staticmethod
    def _is_texture(data: bytes, kind: str) -> bool:
        if not data or len(data) < 100 or len(data) > TEXTURE_MAX_BYTES:
            return False
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24:
            return False
        if data[12:16] != b"IHDR":
            return False
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        if width < 64 or height < 32 or width > 1024 or height > 1024:
            return False
        if kind == "cape":
            return width == 2 * height
        return width == height or width == 2 * height

    # ------------------------------------------------------- change skin/cape
    def _msa_session(self, account: dict) -> tuple[dict, str]:
        if account.get("type") != "msa":
            raise AuthError("Смена скина и плаща доступна только для аккаунта Microsoft")
        current = self.refresh_if_needed(account)
        token = str(current.get("access_token") or "")
        if not token:
            raise AuthError("Нет токена Minecraft Services — войдите заново")
        return current, token

    def _profile_data(self, account: dict, token: str) -> dict:
        data = self.app.http.get_json(
            MC_PROFILE_URL, headers={"Authorization": f"Bearer {token}"}
        )
        if not isinstance(data, dict):
            raise AuthError("Minecraft Services вернул некорректный профиль")
        return data

    def capes(self, account: dict) -> list[dict]:
        current, token = self._msa_session(account)
        data = self._profile_data(current, token)
        result = []
        for item in data.get("capes") or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "")
            if url.startswith("http://textures.minecraft.net/"):
                url = "https://" + url[len("http://"):]
            result.append({
                "id": str(item.get("id") or ""),
                "alias": str(item.get("alias") or ""),
                "url": url,
                "active": str(item.get("state") or "").upper() == "ACTIVE",
            })
        return result

    def set_skin(self, account: dict, image: bytes, variant: str = "classic") -> dict:
        if not self._is_texture(image, "skin"):
            raise ValueError("Скин должен быть PNG 64×64 или 64×32")
        variant = "slim" if str(variant or "").lower() == "slim" else "classic"
        current, token = self._msa_session(account)
        self.app.http.post_multipart(
            MC_SKINS_URL,
            {"variant": variant},
            {"file": ("skin.png", image, "image/png")},
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        cache, marker = self._texture_paths(current, "skin")
        try:
            atomic_write(cache, image)
            marker.unlink(missing_ok=True)
        except OSError:
            pass
        self.invalidate_textures(current, "avatar")
        return {"ok": True, "variant": variant}

    def set_cape(self, account: dict, cape_id: str | None = None) -> dict:
        current, token = self._msa_session(account)
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if cape_id:
            self.app.http.request(
                "PUT",
                MC_CAPES_ACTIVE_URL,
                headers={**headers, "Content-Type": "application/json"},
                body=json.dumps({"capeId": str(cape_id)}).encode("utf-8"),
                timeout=30,
            )
        else:
            self.app.http.request("DELETE", MC_CAPES_ACTIVE_URL, headers=headers, timeout=30)
        self.invalidate_textures(current, "cape")
        if cape_id:
            try:
                data = self._profile_data(current, token)
                active = next(
                    (item for item in data.get("capes") or []
                     if isinstance(item, dict)
                     and str(item.get("state") or "").upper() == "ACTIVE"),
                    None,
                )
                url = str((active or {}).get("url") or "")
                if url:
                    if url.startswith("http://textures.minecraft.net/"):
                        url = "https://" + url[len("http://"):]
                    image = self.app.http.request("GET", url, timeout=15)
                    if self._is_texture(image, "cape"):
                        cache, marker = self._texture_paths(current, "cape")
                        atomic_write(cache, image)
                        marker.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
        return {"ok": True}

    # ------------------------------------------------------------- microsoft
    def _client_id(self) -> str:
        return str(self.config.get("microsoft_client_id") or DEFAULT_CLIENT_ID)

    def start_device_flow(self) -> dict:
        payload = {"client_id": self._client_id(), "scope": SCOPE}
        data = self.app.http.post_form(DEVICE_CODE_URL, payload)
        if "device_code" not in data:
            raise AuthError(data.get("error_description") or "Microsoft не выдал код устройства")
        return {
            "device_code": data["device_code"],
            "user_code": data.get("user_code"),
            "verification_uri": data.get("verification_uri") or "https://microsoft.com/link",
            "expires_in": int(data.get("expires_in") or 900),
            "interval": max(int(data.get("interval") or 5), 2),
        }

    def poll_device_flow(self, device: dict, task: Any = None) -> dict:
        deadline = time.time() + int(device.get("expires_in") or 900)
        interval = int(device.get("interval") or 5)
        fields = {
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "client_id": self._client_id(),
            "device_code": device["device_code"],
        }
        while time.time() < deadline:
            if task:
                task.check_cancelled()
                task.progress(10, stage="auth.waiting", detail=device.get("user_code", ""))
            try:
                token = self.app.http.post_form(TOKEN_URL, fields)
            except Exception as exc:  # noqa: BLE001
                message = str(exc)
                if "authorization_pending" in message or "HTTP 400" in message:
                    time.sleep(interval)
                    continue
                if "slow_down" in message:
                    interval += 2
                    time.sleep(interval)
                    continue
                if "expired_token" in message or "code_expired" in message:
                    raise AuthError("Код авторизации истёк. Начните вход заново.") from exc
                if "authorization_declined" in message:
                    raise AuthError("Вход отменён пользователем.") from exc
                raise
            if token.get("access_token"):
                return self.complete_login(token, task=task)
            time.sleep(interval)
        raise AuthError("Время ожидания входа истекло")

    def refresh_token(self, refresh_token: str) -> dict:
        fields = {
            "grant_type": "refresh_token",
            "client_id": self._client_id(),
            "refresh_token": refresh_token,
            "scope": SCOPE,
        }
        return self.app.http.post_form(TOKEN_URL, fields)

    def complete_login(self, token: dict, task: Any = None) -> dict:
        if task:
            task.progress(35, stage="auth.xbox")
        access = token.get("access_token")
        if not access:
            raise AuthError("Microsoft не выдал access_token")

        xbl = self.app.http.post_json(XBL_URL, {
            "Properties": {
                "AuthMethod": "RPS",
                "SiteName": "user.auth.xboxlive.com",
                "RpsTicket": f"d={access}",
            },
            "RelyingParty": "http://auth.xboxlive.com",
            "TokenType": "JWT",
        })
        xbl_token = xbl.get("Token")
        uhs = ((xbl.get("DisplayClaims") or {}).get("xui") or [{}])[0].get("uhs")
        if not xbl_token or not uhs:
            raise AuthError("Xbox Live не выдал токен")

        if task:
            task.progress(55, stage="auth.xsts")
        xsts = self.app.http.post_json(XSTS_URL, {
            "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl_token]},
            "RelyingParty": "rp://api.minecraftservices.com/",
            "TokenType": "JWT",
        })
        xsts_token = xsts.get("Token")
        if not xsts_token:
            raise AuthError("XSTS не выдал токен")
        xuid = str(
            ((xsts.get("DisplayClaims") or {}).get("xui") or [{}])[0].get("xid") or ""
        )

        if task:
            task.progress(70, stage="auth.minecraft")
        mc = self.app.http.post_json(MC_LOGIN_URL, {
            "identityToken": f"XBL3.0 x={uhs};{xsts_token}"
        })
        mc_token = mc.get("access_token")
        if not mc_token:
            raise AuthError("Minecraft Services не выдал токен")

        profile = self.app.http.get_json(
            MC_PROFILE_URL, headers={"Authorization": f"Bearer {mc_token}"}
        )
        if not profile.get("id") or not profile.get("name"):
            raise AuthError("У аккаунта нет лицензии Minecraft: Java Edition")

        account = {
            "id": "msa-" + str(profile["id"])[:12],
            "type": "msa",
            "username": profile["name"],
            "uuid": self._dashed_uuid(profile["id"]),
            "access_token": mc_token,
            "refresh_token": token.get("refresh_token") or "",
            "expires_at": int(time.time()) + int(mc.get("expires_in") or 86400),
            "xuid": xuid,
        }

        accounts = [a for a in self.config.accounts if a.get("id") != account["id"]]
        accounts.append(account)
        self.config.save_accounts(accounts)
        self.select(account["id"])
        if task:
            task.progress(100, stage="auth.done", detail=account["username"])
        return account

    @staticmethod
    def _dashed_uuid(raw: str) -> str:
        raw = raw.replace("-", "")
        if len(raw) != 32:
            return raw
        return f"{raw[0:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:32]}"

    def refresh_if_needed(self, account: dict) -> dict:
        if account.get("type") != "msa":
            return account
        expires = int(account.get("expires_at") or 0)
        if expires and expires - time.time() > 300:
            return account
        refresh = account.get("refresh_token")
        if not refresh:
            raise AuthError("Сессия Microsoft истекла. Войдите заново.")
        try:
            token = self.refresh_token(refresh)
            return self.complete_login(token)
        except Exception as exc:  # noqa: BLE001
            raise AuthError(f"Не удалось обновить сессию Microsoft: {exc}") from exc
