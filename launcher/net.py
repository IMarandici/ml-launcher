"""Сетевой слой: JSON-запросы и загрузки с проверкой SHA1/размера."""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

from .doh import AUTH_HOSTS, AddressPool
from .paths import Paths
from .tasks import TaskCancelled
from .util import verify_file

ProgressFn = Callable[[int, int], None]
GuardFn = Callable[[], None]

# BMCLAPI повторяет структуру официальных серверов Mojang/Forge и хорош для
# массовых загрузок (assets). Исторический bmclapi2 сейчас часто не отвечает,
# поэтому его оставляем только резервным доменом.
MIRROR_BMCLAPI = "https://bmclapi.bangbang93.com"
MIRROR_BMCLAPI_ALT = "https://bmclapi2.bangbang93.com"
# Millida — российский лаунчер, который проксирует заблокированные в РФ
# Mojang/Forge/Fabric/Java/Modrinth через собственный API (формат ?url=).
# Это основной источник для России: он отвечает там, где официальные CDN
# недоступны. Для больших пачек assets предпочтительнее BMCLAPI.
MIRROR_MILLIDA = "https://api.millida.net/v2"

DEFAULT_MIRROR = MIRROR_MILLIDA
# Раньше этот адрес сохранялся в конфиг по умолчанию; его чиним при загрузке.
LEGACY_DEFAULT_MIRROR = MIRROR_BMCLAPI_ALT

# Встроенные зеркала. Порядок = порядок перебора в режиме auto: сначала
# выбранное пользователем, затем остальные, и только потом официальный сервер.
BUILTIN_MIRRORS: tuple[dict[str, str], ...] = (
    {"id": "millida", "name": "Millida (Россия)", "url": MIRROR_MILLIDA, "kind": "proxy"},
    {"id": "bmclapi", "name": "BMCLAPI", "url": MIRROR_BMCLAPI, "kind": "prefix"},
    {"id": "bmclapi2", "name": "BMCLAPI (резервный домен)", "url": MIRROR_BMCLAPI_ALT, "kind": "prefix"},
)

# Статусы, при которых имеет смысл повторить запрос к тому же адресу.
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
# Статусы, при которых сразу пробуем второй источник (официальный/зеркало).
FALLBACK_STATUS = RETRYABLE_STATUS | {403, 404, 451}

# Если зеркало не отвечает по сети, не ждём его заново на каждом файле:
# откладываем его на этот срок и пробуем остальные (затем снова проверяем).
MIRROR_RECHECK_SECONDS = 300

# Сколько подряд идущих сетевых отказов официальных серверов нужно, чтобы
# предложить пользователю перейти на зеркало.
MIRROR_SUGGEST_FAILURES = 2

MOJANG_META_HOSTS = {
    "launchermeta.mojang.com",
    "launcher.mojang.com",
    "piston-meta.mojang.com",
    "piston-data.mojang.com",
}

# Хосты, которые умеет проксировать Millida через /launcher/dl?url=.
# Список повторяет SCOPED_HOSTS самого сервиса: остальные адреса не трогаем,
# чтобы не получить 403 и не потерять прямой источник.
PROXY_STYLE_HOSTS = {
    "launchermeta.mojang.com",
    "launcher.mojang.com",
    "piston-meta.mojang.com",
    "piston-data.mojang.com",
    "libraries.minecraft.net",
    "resources.download.minecraft.net",
    "maven.minecraftforge.net",
    "files.minecraftforge.net",
    "maven.neoforged.net",
    "meta.fabricmc.net",
    "maven.fabricmc.net",
    "meta.quiltmc.org",
    "maven.quiltmc.org",
    "api.adoptium.net",
    "api.azul.com",
    "cdn.azul.com",
    "cdn.modrinth.com",
    "edge.forgecdn.net",
    "mediafilez.forgecdn.net",
    "media.forgecdn.net",
}


# Авторизация не ходит через файловые зеркала: через них утекали бы токены.
# Вместо этого для серверов входа подбирается рабочий IP Microsoft (DoH-пул),
# а TLS-сертификат по-прежнему проверяется для исходного имени.
AUTH_CONNECT_BUDGET = 10.0
AUTH_PER_ADDRESS = 4.0

# Безопасные GET-адреса для диагностики входа. Они не создают сессию и не
# требуют токенов, но показывают, доходит ли лаунчер до каждого сервера.
AUTH_PROBES: tuple[dict[str, str], ...] = (
    {
        "id": "microsoft",
        "url": "https://login.microsoftonline.com/consumers/v2.0/.well-known/openid-configuration",
    },
    {"id": "live", "url": "https://login.live.com/"},
    {"id": "xbox", "url": "https://user.auth.xboxlive.com/"},
    {"id": "xsts", "url": "https://xsts.auth.xboxlive.com/"},
    {"id": "minecraft", "url": "https://api.minecraftservices.com/publickeys"},
    {
        "id": "session",
        "url": "https://sessionserver.mojang.com/session/minecraft/profile/"
        "00000000000000000000000000000000",
    },
)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS-соединение с выбором рабочего IP для серверов авторизации.

    Имя хоста остаётся исходным, поэтому SNI, заголовок Host и проверка
    сертификата не меняются — подменяется только адрес, к которому идёт TCP.
    """

    def __init__(self, host: str, *, pool: AddressPool | None = None, **kwargs: Any):
        super().__init__(host, **kwargs)
        self._pool = pool
        self._original_create = self._create_connection

    def connect(self) -> None:
        host = str(self.host or "").lower().rstrip(".")
        if self._pool is None or self._tunnel_host or host not in AUTH_HOSTS:
            return super().connect()

        addresses = self._pool.order(host)
        if not addresses:
            return super().connect()

        deadline = time.monotonic() + AUTH_CONNECT_BUDGET
        last_error: OSError | None = None
        try:
            for ip in addresses:
                remaining = deadline - time.monotonic()
                if remaining <= 0.5:
                    break

                def create(
                    address: tuple[str, int],
                    timeout: float | None = None,
                    source_address: tuple[str, int] | None = None,
                    _ip: str = ip,
                ) -> socket.socket:
                    return socket.create_connection(
                        (_ip, address[1]), timeout, source_address
                    )

                self._create_connection = create
                original_timeout = self.timeout
                self.timeout = min(
                    float(original_timeout or AUTH_PER_ADDRESS),
                    AUTH_PER_ADDRESS,
                    remaining,
                )
                try:
                    super().connect()
                except OSError as exc:
                    last_error = exc
                    self._pool.mark(host, ip, False)
                    if self.sock is not None:
                        try:
                            self.sock.close()
                        except OSError:
                            pass
                        self.sock = None
                    continue
                else:
                    self._pool.mark(host, ip, True)
                    return
                finally:
                    self.timeout = original_timeout

            # Пул не помог — пробуем обычный системный резолвер.
            self._create_connection = self._original_create
            self.sock = None
            try:
                super().connect()
            except OSError:
                if last_error is not None:
                    raise last_error
                raise
        finally:
            self._create_connection = self._original_create


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, pool: AddressPool, **kwargs: Any):
        super().__init__(**kwargs)
        self._pool = pool

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(
            _PinnedHTTPSConnection,
            req,
            context=self._context,
            pool=self._pool,
        )


def list_mirrors() -> list[dict[str, str]]:
    """Встроенные зеркала для интерфейса настроек."""
    return [dict(item) for item in BUILTIN_MIRRORS]


def mirror_kind(base: str) -> str:
    """Тип зеркала: 'prefix' (BMCLAPI) или 'proxy' (Millida и подобные)."""
    host = (urllib.parse.urlsplit(str(base or "").strip()).hostname or "").lower()
    if host == "millida.net" or host.endswith(".millida.net"):
        return "proxy"
    return "prefix"


def _adoptium_github(parsed: urllib.parse.SplitResult) -> bool:
    """Релизы Adoptium на GitHub — единственный путь GitHub, который зеркалит Millida."""
    path = parsed.path or "/"
    return (parsed.hostname or "").lower() == "github.com" and path.startswith("/adoptium/")


def _proxy_mirror_url(
    url: str, parsed: urllib.parse.SplitResult, host: str, base_parsed: urllib.parse.SplitResult
) -> str | None:
    base_path = base_parsed.path.rstrip("/")
    base = urllib.parse.urlunsplit(
        (base_parsed.scheme, base_parsed.netloc, base_path, "", "")
    )
    if host == "api.modrinth.com":
        # https://api.modrinth.com/v2/search?limit=20 ->
        # {base}/launcher/mr/v2/search?limit=20
        path = parsed.path or "/"
        suffix = f"?{parsed.query}" if parsed.query else ""
        return f"{base}/launcher/mr{path}{suffix}"
    if host in PROXY_STYLE_HOSTS or _adoptium_github(parsed):
        return f"{base}/launcher/dl?url={urllib.parse.quote(url, safe='')}"
    return None


def mirror_url(url: str, base: str = DEFAULT_MIRROR) -> str | None:
    """Переводит официальный URL в адрес зеркала.

    Поддерживает два формата:
    * prefix (BMCLAPI): общий базовый адрес и собственные префиксы /maven,
      /assets, /fabric-meta;
    * proxy (Millida): исходный адрес уходит параметром ?url= или через
      /launcher/mr/ для API Modrinth.

    Возвращает None, если адрес зеркалировать нельзя (например, Microsoft
    OAuth, сессии Mojang или неизвестный Maven-хост).
    """
    text = str(url or "")
    parsed = urllib.parse.urlsplit(text)
    host = (parsed.hostname or "").lower()
    if not host:
        return None

    base_parsed = urllib.parse.urlsplit(str(base or "").strip())
    if base_parsed.scheme not in ("http", "https") or not base_parsed.netloc:
        base_parsed = urllib.parse.urlsplit(DEFAULT_MIRROR)
        base = DEFAULT_MIRROR

    if mirror_kind(base) == "proxy":
        return _proxy_mirror_url(text, parsed, host, base_parsed)

    path = parsed.path or "/"
    prefix = ""
    if host in MOJANG_META_HOSTS:
        pass
    elif host == "libraries.minecraft.net":
        prefix = "/maven"
    elif host == "resources.download.minecraft.net":
        prefix = "/assets"
    elif host in ("maven.minecraftforge.net", "maven.fabricmc.net"):
        prefix = "/maven"
    elif host == "maven.neoforged.net":
        # https://maven.neoforged.net/releases/net/... -> /maven/net/...
        if path.startswith("/releases/"):
            path = path[len("/releases"):]
        prefix = "/maven"
    elif host == "meta.fabricmc.net":
        prefix = "/fabric-meta"
    elif host in ("repo1.maven.org", "repo.maven.apache.org"):
        if path.startswith("/maven2/"):
            path = path[len("/maven2"):]
        prefix = "/maven"
    elif host == "files.minecraftforge.net":
        if path.startswith("/maven/"):
            path = path[len("/maven"):]
            prefix = "/maven"
        else:
            # promotions_slim.json у BMCLAPI нет — оставляем официальный адрес.
            return None
    else:
        return None

    base_path = base_parsed.path.rstrip("/")
    new_path = f"{base_path}{prefix}{path}"
    return urllib.parse.urlunsplit(
        (base_parsed.scheme, base_parsed.netloc, new_path, parsed.query, parsed.fragment)
    )


def _valid_mirror(value: str) -> str:
    parsed = urllib.parse.urlsplit(str(value or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return DEFAULT_MIRROR
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "")
    )


class NetworkError(RuntimeError):
    pass


class HttpStatusError(NetworkError):
    def __init__(self, status: int, url: str, body: str = ""):
        super().__init__(f"HTTP {status} для {url}")
        self.status = status
        self.url = url
        self.body = body


class HttpClient:
    def __init__(
        self,
        paths: Paths,
        user_agent: str,
        retries: int = 3,
        timeout: int = 45,
        config: Any = None,
    ):
        self.paths = paths
        self.user_agent = user_agent
        self.retries = max(1, int(retries))
        self.timeout = timeout
        self.config = config
        self._local = threading.local()
        # None — ещё не проверяли; True/False — какой источник сработал последним.
        self._prefer_mirror: bool | None = None
        # Временные настройки для проверки соединения без сохранения.
        self._override_network: dict | None = None
        # Зеркала, не ответившие по сети: адрес -> время сбоя (monotonic).
        self._mirror_down: dict[str, float] = {}
        self._mirror_lock = threading.Lock()
        # Подряд идущие отказы официальных серверов: после пары таких отказов
        # интерфейс предлагает перейти на зеркало.
        self._official_failures = 0
        self._mirror_hint = False
        self._official_lock = threading.Lock()
        # Рабочие IP серверов входа Microsoft/Mojang (DoH-пул).
        self._address_pool = AddressPool()

    # ------------------------------------------------------------- helpers
    def _network(self) -> dict:
        if self._override_network is not None:
            value: dict = {}
            if self.config is not None:
                try:
                    stored = self.config.get("network", {}) or {}
                except Exception:  # noqa: BLE001
                    stored = {}
                if isinstance(stored, dict):
                    value.update(stored)
            value.update(self._override_network)
            return value
        if self.config is None:
            return {}
        try:
            value = self.config.get("network", {}) or {}
        except Exception:  # noqa: BLE001
            return {}
        return value if isinstance(value, dict) else {}

    def source_mode(self) -> str:
        mode = str(self._network().get("download_source") or "official").lower()
        return mode if mode in ("auto", "official", "mirror") else "official"

    def mirror_base(self) -> str:
        return _valid_mirror(str(self._network().get("mirror") or DEFAULT_MIRROR))

    def mirror_entries(self) -> list[dict]:
        """Зеркала в порядке перебора: выбранное, затем остальные встроенные."""
        configured = self.mirror_base()
        entries: list[dict] = []
        seen: set[str] = set()
        for item in BUILTIN_MIRRORS:
            url = _valid_mirror(item["url"])
            if url in seen:
                continue
            seen.add(url)
            entries.append({"id": item["id"], "name": item["name"], "url": url})
        if configured not in seen:
            entries.append({"id": "custom", "name": "Своё зеркало", "url": configured})
        for entry in entries:
            entry["configured"] = entry["url"] == configured
        entries.sort(key=lambda entry: 0 if entry["configured"] else 1)
        return entries

    def mirror_bases(self) -> list[str]:
        return [entry["url"] for entry in self.mirror_entries()]

    def _mirror_is_down(self, base: str) -> bool:
        with self._mirror_lock:
            failed_at = self._mirror_down.get(base)
            if failed_at is None:
                return False
            if time.monotonic() - failed_at >= MIRROR_RECHECK_SECONDS:
                self._mirror_down.pop(base, None)
                return False
            return True

    def _mark_mirror(self, base: str | None, ok: bool) -> None:
        if not base:
            return
        with self._mirror_lock:
            if ok:
                self._mirror_down.pop(base, None)
            else:
                self._mirror_down[base] = time.monotonic()

    def _candidate_base(self, candidate: str) -> str | None:
        """К какому зеркалу относится адрес (для запоминания сбоев)."""
        for base in self.mirror_bases():
            if candidate == base or candidate.startswith(base.rstrip("/") + "/"):
                return base
        return None

    def _ordered_bases(self, proxy_last: bool = False) -> list[str]:
        """Рабочие зеркала первыми, недавно упавшие — в конце.

        proxy_last используется для массовых assets: у прокси-зеркал есть
        ограничение на число запросов, поэтому сначала пробуем BMCLAPI.
        """
        bases = self.mirror_bases()
        down = [base for base in bases if self._mirror_is_down(base)]
        up = [base for base in bases if base not in down]
        if proxy_last:
            up = [base for base in up if mirror_kind(base) != "proxy"] + [
                base for base in up if mirror_kind(base) == "proxy"
            ]
        return up + down

    def _proxy(self) -> str:
        return str(self._network().get("proxy") or "").strip()

    def reload_network(self) -> None:
        """Сбрасывает выбранный источник и открытые соединения после смены настроек."""
        self._prefer_mirror = None
        self._local = threading.local()
        self._address_pool.clear()
        with self._mirror_lock:
            self._mirror_down.clear()
        with self._official_lock:
            self._official_failures = 0
            self._mirror_hint = False

    def _opener(self) -> urllib.request.OpenerDirector:
        proxy = self._proxy()
        opener = getattr(self._local, "opener", None)
        if opener is None or getattr(self._local, "proxy", object()) != proxy:
            handlers: list[urllib.request.BaseHandler] = []
            if proxy:
                handlers.append(
                    urllib.request.ProxyHandler({"http": proxy, "https": proxy})
                )
            # Свой HTTPS-handler нужен всегда: для обычных хостов он работает
            # как стандартный, а для серверов входа выбирает рабочий IP.
            handlers.append(_PinnedHTTPSHandler(self._address_pool))
            opener = urllib.request.build_opener(*handlers)
            self._local.opener = opener
            self._local.proxy = proxy
        return opener

    def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        headers = {
            "User-Agent": self.user_agent,
            "Accept-Encoding": "identity",
        }
        if extra:
            headers.update({k: v for k, v in extra.items() if v})
        return headers

    def _sleep(self, attempt: int) -> None:
        time.sleep(min(0.5 * (2**attempt), 8.0))

    def _candidates(self, url: str) -> list[tuple[str, bool, bool]]:
        """Список адресов для запроса: (url, это_зеркало, можно_зеркалировать)."""
        mirrored: list[tuple[str, bool, bool]] = []
        seen: set[str] = set()
        mode = self.source_mode()
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
        proxy_last = mode == "auto" and host == "resources.download.minecraft.net"
        for base in self._ordered_bases(proxy_last=proxy_last):
            candidate = mirror_url(url, base)
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            mirrored.append((candidate, True, True))
        if not mirrored:
            return [(url, False, False)]
        if mode == "official":
            return [(url, False, True)]
        if mode == "mirror":
            return mirrored
        official = (url, False, True)
        # auto: сначала все зеркала (BMCLAPI/Millida обычно и доступны в России),
        # если ничего не ответило — официальный сервер. После серии неудач
        # официальный становится первым, чтобы не ждать таймаут на каждом файле.
        if self._prefer_mirror is False:
            return [official, *mirrored]
        return [*mirrored, official]

    def _candidate_timeout(self, timeout: int | None) -> int:
        base = int(timeout or self.timeout)
        if self.source_mode() == "auto":
            # Не ждём 45 секунд на заблокированном источнике, чтобы успеть
            # переключиться на второй. Для чтения больших файлов этого хватает.
            return min(base, 15)
        return base

    def _note_success(self, candidate: str, is_mirror: bool, mirrorable: bool) -> None:
        if is_mirror:
            self._mark_mirror(self._candidate_base(candidate), True)
        if mirrorable and self.source_mode() == "auto":
            self._prefer_mirror = is_mirror
        if not is_mirror:
            self._note_official_success(mirrorable)

    def _note_failure(self, is_mirror: bool, mirrorable: bool) -> None:
        if mirrorable and self.source_mode() == "auto":
            self._prefer_mirror = not is_mirror

    def _note_official_failure(self, is_mirror: bool, mirrorable: bool) -> None:
        """Считает подряд идущие отказы официального сервера.

        После нескольких отказов интерфейс предлагает перейти на зеркало,
        поэтому считаем только адреса, которые зеркало умеет отдавать, и
        только в режиме «только официальные серверы».
        """
        if is_mirror or not mirrorable or self.source_mode() != "official":
            return
        with self._official_lock:
            self._official_failures += 1
            if self._official_failures >= MIRROR_SUGGEST_FAILURES:
                self._mirror_hint = True

    def _note_official_success(self, mirrorable: bool) -> None:
        if not mirrorable or self.source_mode() != "official":
            return
        with self._official_lock:
            self._official_failures = 0
            self._mirror_hint = False

    def best_mirror(self) -> str:
        """Первое доступное зеркало: выбранное пользователем, если оно отвечает."""
        entries = self.mirror_entries()
        for entry in entries:
            if not self._mirror_is_down(entry["url"]):
                return entry["url"]
        return entries[0]["url"] if entries else DEFAULT_MIRROR

    def mirror_hint(self) -> dict[str, Any] | None:
        """Предложение перейти на зеркало после серии отказов официальных серверов."""
        with self._official_lock:
            if not self._mirror_hint:
                return None
            failures = self._official_failures
        if self.source_mode() != "official":
            return None
        return {
            "reason": "official_unreachable",
            "failures": failures,
            "mirror": self.best_mirror(),
            "mirrors": [
                {
                    "id": entry["id"],
                    "name": entry["name"],
                    "url": entry["url"],
                    "down": self._mirror_is_down(entry["url"]),
                }
                for entry in self.mirror_entries()
            ],
        }

    def dismiss_mirror_hint(self) -> None:
        with self._official_lock:
            self._official_failures = 0
            self._mirror_hint = False

    def _note_unreachable(self, candidate: str, is_mirror: bool) -> None:
        """Запоминает сетевой отказ конкретного зеркала, чтобы не ждать его снова."""
        if is_mirror:
            self._mark_mirror(self._candidate_base(candidate), False)

    # ------------------------------------------------------------ requests
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: int | None = None,
        retries: int | None = None,
    ) -> bytes:
        last_error: Exception | None = None
        attempts = max(1, int(retries if retries is not None else self.retries))
        candidates = self._candidates(url)
        auth_host = (
            urllib.parse.urlsplit(str(url or "")).hostname or ""
        ).lower() in AUTH_HOSTS
        for attempt in range(attempts):
            retry_again = False
            for index, (candidate, is_mirror, mirrorable) in enumerate(candidates):
                req = urllib.request.Request(
                    candidate, data=body, headers=self._headers(headers), method=method
                )
                try:
                    with self._opener().open(
                        req, timeout=self._candidate_timeout(timeout)
                    ) as resp:
                        data = resp.read()
                    self._note_success(candidate, is_mirror, mirrorable)
                    return data
                except urllib.error.HTTPError as exc:
                    text = ""
                    try:
                        text = exc.read().decode("utf-8", "replace")[:500]
                    except Exception:  # noqa: BLE001
                        pass
                    last_error = HttpStatusError(exc.code, candidate, text)
                    if exc.code == 429:
                        # Ограничение частоты запросов: не долбим это зеркало
                        # на каждом следующем файле.
                        self._note_unreachable(candidate, is_mirror)
                    if exc.code in RETRYABLE_STATUS or exc.code == 451:
                        self._note_official_failure(is_mirror, mirrorable)
                    if exc.code in FALLBACK_STATUS and index + 1 < len(candidates):
                        if exc.code in (403, 451):
                            # Источник отвечает, но запрещает доступ — это не
                            # свойство отдельного файла.
                            self._note_failure(is_mirror, mirrorable)
                        continue
                    if exc.code in RETRYABLE_STATUS and attempt + 1 < attempts:
                        self._sleep(attempt)
                        retry_again = True
                        break
                    raise last_error from exc
                except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                    last_error = exc
                    self._note_unreachable(candidate, is_mirror)
                    self._note_official_failure(is_mirror, mirrorable)
                    if index + 1 < len(candidates):
                        self._note_failure(is_mirror, mirrorable)
                        continue
                    if attempt + 1 < attempts:
                        self._sleep(attempt)
                        retry_again = True
                        break
                    hint = (
                        "Сервер входа Microsoft недоступен. Включите VPN или "
                        "HTTP(S)-прокси в настройках сети: файловые зеркала "
                        "не проксируют авторизацию и токены."
                        if auth_host
                        else "Проверьте подключение или выберите зеркало в настройках."
                    )
                    raise NetworkError(
                        f"Сеть недоступна: {candidate}: {exc}. {hint}"
                    ) from exc
            if retry_again:
                continue
        hint = (
            " Для входа включите VPN/прокси в настройках сети."
            if auth_host
            else ""
        )
        raise NetworkError(
            f"Не удалось выполнить запрос: {url}: {last_error}.{hint}"
        )

    def get_json(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        raw = self.request("GET", url, headers=headers, timeout=timeout)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise NetworkError(f"Некорректный JSON от {url}") from exc

    def post_json(
        self,
        url: str,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        merged = {"Content-Type": "application/json", "Accept": "application/json"}
        if headers:
            merged.update(headers)
        raw = self.request(
            "POST", url, headers=merged, body=json.dumps(payload).encode("utf-8"), timeout=timeout
        )
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise NetworkError(f"Некорректный JSON от {url}") from exc

    def post_form(
        self,
        url: str,
        fields: dict[str, str],
        *,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        merged = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        if headers:
            merged.update(headers)
        body = urllib.parse.urlencode(fields).encode("utf-8")
        raw = self.request("POST", url, headers=merged, body=body, timeout=timeout)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise NetworkError(f"Некорректный JSON от {url}") from exc

    def post_multipart(
        self,
        url: str,
        fields: dict[str, str],
        files: dict[str, tuple[str, bytes, str]],
        *,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        boundary = "----MLLauncher" + uuid.uuid4().hex
        chunks: list[bytes] = []
        for name, value in fields.items():
            chunks.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                f"\r\n\r\n{value}\r\n".encode("utf-8")
            )
        for name, (filename, data, content_type) in files.items():
            chunks.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode("utf-8")
            )
            chunks.append(data)
            chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
        merged = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        }
        if headers:
            merged.update(headers)
        raw = self.request(
            "POST", url, headers=merged, body=b"".join(chunks), timeout=timeout
        )
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise NetworkError(f"Некорректный JSON от {url}") from exc

    # ----------------------------------------------------------- downloads
    def _download_once(
        self,
        url: str,
        dest: Path,
        tmp: Path,
        *,
        sha1: str | None,
        size: int | None,
        headers: dict[str, str] | None,
        progress: ProgressFn | None,
        timeout: int | None,
        guard: GuardFn | None = None,
    ) -> None:
        req = urllib.request.Request(url, headers=self._headers(headers), method="GET")
        with self._opener().open(req, timeout=self._candidate_timeout(timeout)) as resp:
            total = int(resp.headers.get("Content-Length") or size or 0)
            done = 0
            with open(tmp, "wb") as fh:
                while True:
                    if guard:
                        guard()
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
            if total and done < total:
                raise NetworkError(f"Обрыв загрузки {url}: {done}/{total}")
        if guard:
            guard()
        if not verify_file(tmp, sha1, size):
            raise NetworkError(f"Файл повреждён: {url}")
        os.replace(tmp, dest)

    def download(
        self,
        url: str,
        dest: Path,
        *,
        sha1: str | None = None,
        size: int | None = None,
        headers: dict[str, str] | None = None,
        progress: ProgressFn | None = None,
        timeout: int | None = None,
        guard: GuardFn | None = None,
    ) -> Path:
        dest = self.paths.ensure(dest)
        if verify_file(dest, sha1, size):
            if progress:
                total = int(size or dest.stat().st_size)
                progress(total, total)
            return dest

        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        last_error: Exception | None = None
        candidates = self._candidates(url)
        for attempt in range(self.retries):
            retry_again = False
            for index, (candidate, is_mirror, mirrorable) in enumerate(candidates):
                if guard:
                    guard()
                try:
                    self._download_once(
                        candidate,
                        dest,
                        tmp,
                        sha1=sha1,
                        size=size,
                        headers=headers,
                        progress=progress,
                        timeout=timeout,
                        guard=guard,
                    )
                    self._note_success(candidate, is_mirror, mirrorable)
                    return dest
                except TaskCancelled:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    raise
                except urllib.error.HTTPError as exc:
                    text = ""
                    try:
                        text = exc.read().decode("utf-8", "replace")[:500]
                    except Exception:  # noqa: BLE001
                        pass
                    last_error = HttpStatusError(exc.code, candidate, text)
                    if exc.code == 429:
                        self._note_unreachable(candidate, is_mirror)
                    if exc.code in RETRYABLE_STATUS or exc.code == 451:
                        self._note_official_failure(is_mirror, mirrorable)
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    if exc.code in FALLBACK_STATUS and index + 1 < len(candidates):
                        if exc.code in (403, 451):
                            # Источник отвечает, но запрещает доступ — это не
                            # свойство отдельного файла.
                            self._note_failure(is_mirror, mirrorable)
                        continue
                    if exc.code in RETRYABLE_STATUS and attempt + 1 < self.retries:
                        self._sleep(attempt)
                        retry_again = True
                        break
                    raise last_error from exc
                except HttpStatusError:
                    raise
                except (NetworkError, urllib.error.URLError, OSError) as exc:
                    last_error = exc
                    self._note_unreachable(candidate, is_mirror)
                    self._note_official_failure(is_mirror, mirrorable)
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    if index + 1 < len(candidates):
                        self._note_failure(is_mirror, mirrorable)
                        continue
                    if attempt + 1 < self.retries:
                        self._sleep(attempt)
                        retry_again = True
                        break
            if retry_again:
                continue
        raise NetworkError(
            f"Не удалось скачать {url}: {last_error}. "
            "Проверьте подключение или выберите зеркало в настройках."
        )

    def download_many(
        self,
        items: Iterable[dict[str, Any]],
        *,
        concurrency: int = 8,
        progress: Callable[[int, int], None] | None = None,
        guard: GuardFn | None = None,
    ) -> list[str]:
        """Скачивает список файлов параллельно. items: url/dest/sha1/size.

        guard вызывается перед каждой загрузкой и во время чтения, поэтому
        отмена задачи прерывает и оставшиеся файлы.
        """
        from concurrent.futures import as_completed

        jobs = [item for item in items if item]
        errors: list[str] = []
        completed = 0
        lock = threading.Lock()
        total = len(jobs)
        if not jobs:
            return errors

        def worker(item: dict[str, Any]) -> None:
            self.download(
                item["url"],
                Path(item["dest"]),
                sha1=item.get("sha1"),
                size=item.get("size"),
                headers=item.get("headers"),
                guard=guard,
            )

        pool = ThreadPoolExecutor(max_workers=max(1, min(concurrency, 16)))
        futures = {pool.submit(worker, item): item for item in jobs}
        try:
            for future in as_completed(futures):
                item = futures[future]
                try:
                    future.result()
                except TaskCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{item.get('dest')}: {exc}")
                with lock:
                    completed += 1
                    if progress:
                        progress(completed, total)
        except TaskCancelled:
            for future in futures:
                future.cancel()
            raise
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        if errors:
            raise NetworkError("Часть файлов не скачана:\n" + "\n".join(errors[:10]))
        return errors

    # ---------------------------------------------------------- diagnostics
    def _probe(
        self, url: str, timeout: int, reachable: bool = False
    ) -> dict[str, Any]:
        started = time.monotonic()
        try:
            req = urllib.request.Request(url, headers=self._headers(None), method="GET")
            with self._opener().open(req, timeout=timeout) as resp:
                resp.read()
                status = int(getattr(resp, "status", 200) or 200)
            return {
                "ok": True,
                "status": status,
                "ms": int((time.monotonic() - started) * 1000),
            }
        except urllib.error.HTTPError as exc:
            # Для диагностики входа любой ответ сервера — уже успех: 401/404
            # означают, что запрос дошёл, а не утонул в блокировке.
            if reachable:
                return {
                    "ok": True,
                    "status": exc.code,
                    "ms": int((time.monotonic() - started) * 1000),
                }
            return {
                "ok": False,
                "status": exc.code,
                "ms": int((time.monotonic() - started) * 1000),
                "error": f"HTTP {exc.code}",
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "status": None,
                "ms": int((time.monotonic() - started) * 1000),
                "error": str(exc)[:300],
            }

    def test_sources(self, timeout: int = 10, overrides: dict | None = None) -> dict[str, Any]:
        """Проверяет доступность официального сервера и всех зеркал.

        overrides позволяет проверить ещё не сохранённые настройки (зеркало,
        прокси, режим) — так кнопка «Проверить соединение» реагирует на правки
        в форме сразу.
        """
        timeout = max(3, min(int(timeout or 10), 20))
        previous = self._override_network
        if overrides:
            self._override_network = dict(overrides)
            self._local = threading.local()
        try:
            official_url = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
            entries = self.mirror_entries()
            jobs: list[tuple[dict, Any]] = []
            auth_jobs: list[tuple[dict[str, str], Any]] = []
            workers = len(entries) + 1 + len(AUTH_PROBES)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                official_future = pool.submit(self._probe, official_url, timeout)
                for entry in entries:
                    probe_url = mirror_url(official_url, entry["url"]) or entry["url"]
                    jobs.append((entry, pool.submit(self._probe, probe_url, timeout)))
                for probe in AUTH_PROBES:
                    auth_jobs.append(
                        (
                            probe,
                            pool.submit(self._probe, probe["url"], timeout, True),
                        )
                    )
                official = official_future.result()
                for entry, future in jobs:
                    entry["probe_url"] = mirror_url(official_url, entry["url"]) or entry["url"]
                    entry["result"] = future.result()
                    # Результат проверки сразу учитывается при загрузке: упавшее
                    # по сети зеркало не будет тормозить каждый следующий файл.
                    if entry["result"].get("ok"):
                        self._mark_mirror(entry["url"], True)
                    elif entry["result"].get("status") is None:
                        self._mark_mirror(entry["url"], False)
                auth: list[dict[str, Any]] = []
                for probe, future in auth_jobs:
                    auth.append(
                        {
                            "id": probe["id"],
                            "url": probe["url"],
                            "result": future.result(),
                        }
                    )
            configured = self.mirror_base()
            current = next(
                (entry["result"] for entry in entries if entry["url"] == configured),
                {"ok": False, "status": None, "ms": 0, "error": "нет зеркала"},
            )
            return {
                "mode": self.source_mode(),
                "official": official,
                "mirror": current,
                "mirror_url": configured,
                "mirrors": entries,
                "auth": auth,
            }
        finally:
            if overrides:
                self._override_network = previous
                self._local = threading.local()
