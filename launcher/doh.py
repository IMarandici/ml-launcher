"""Подбор рабочего IP для серверов входа Microsoft/Mojang.

В России провайдер или ТСПУ может отдавать недостижимый адрес для
``api.minecraftservices.com`` или блокировать один из anycast-адресов Azure.
У Microsoft их несколько, и разные DNS-резолверы возвращают разные адреса.
Мы собираем пул через DNS-over-HTTPS и системный резолвер, а затем пробуем
адреса по очереди, обязательно проверяя TLS-сертификат исходного имени.

Это не прокси и не «зеркало» авторизации: DoH отдаёт только IP, само
соединение идёт напрямую к Microsoft, токены третьим лицам не передаются.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from . import USER_AGENT

# Хосты, для которых имеет смысл подбирать адрес. Это вход Microsoft/Xbox,
# профиль и сессии Mojang, а также текстуры скинов.
AUTH_HOSTS = frozenset(
    {
        "api.minecraftservices.com",
        "sessionserver.mojang.com",
        "login.live.com",
        "login.microsoftonline.com",
        "user.auth.xboxlive.com",
        "xsts.auth.xboxlive.com",
        "api.mojang.com",
        "textures.minecraft.net",
    }
)

# Публичные DoH-резолверы. Запросы к ним идут без токенов — только имя хоста.
# Если один недоступен, остальные всё равно дают адреса.
DOH_PROVIDERS: tuple[str, ...] = (
    "https://cloudflare-dns.com/dns-query?name={host}&type=A",
    "https://dns.google/resolve?name={host}&type=A",
    "https://dns.adguard-dns.com/resolve?name={host}&type=A",
)

DOH_TIMEOUT = 5.0
POOL_TTL = 600.0
NEGATIVE_TTL = 60.0
FAIL_RECHECK = 300.0
MAX_ADDRESSES = 12


def _ipv4(value: object) -> str | None:
    try:
        return str(ipaddress.IPv4Address(str(value)))
    except (ipaddress.AddressValueError, ValueError):
        return None


def _doh_lookup(url: str) -> list[str]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/dns-json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=DOH_TIMEOUT) as response:
        raw = response.read()
    data = json.loads(raw.decode("utf-8", "replace"))
    answers = data.get("Answer") if isinstance(data, dict) else None
    if not isinstance(answers, list):
        return []
    result: list[str] = []
    for answer in answers:
        if not isinstance(answer, dict) or answer.get("type") != 1:
            continue
        ip = _ipv4(answer.get("data"))
        if ip:
            result.append(ip)
    return result


def _system_lookup(host: str) -> list[str]:
    infos = socket.getaddrinfo(
        host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM
    )
    result: list[str] = []
    for info in infos:
        ip = _ipv4(info[4][0])
        if ip:
            result.append(ip)
    return result


def _resolve_pool(host: str) -> list[str]:
    """Собирает адреса из всех источников, чередуя резолверы.

    Чередование важно: разные провайдеры возвращают разные anycast-адреса,
    и первый адрес Cloudflare может быть недоступен, пока адрес Google работает.
    """
    sources: list[Callable[[], list[str]]] = [
        (lambda template=template: _doh_lookup(template.format(host=host)))
        for template in DOH_PROVIDERS
    ]
    sources.append(lambda: _system_lookup(host))

    results: list[list[str] | None] = [None] * len(sources)
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        futures = {pool.submit(source): index for index, source in enumerate(sources)}
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception:  # noqa: BLE001
                results[index] = []

    ordered: list[str] = []
    seen: set[str] = set()
    longest = max((len(item) for item in results if item), default=0)
    for position in range(longest):
        for item in results:
            if not item or position >= len(item):
                continue
            ip = item[position]
            if ip not in seen:
                seen.add(ip)
                ordered.append(ip)
    return ordered


class AddressPool:
    """Пул адресов с запоминанием удачных и неудачных попыток."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pools: dict[str, tuple[float, list[str]]] = {}
        self._health: dict[tuple[str, str], tuple[bool, float]] = {}
        self._host_locks: dict[str, threading.Lock] = {}

    def clear(self) -> None:
        with self._lock:
            self._pools.clear()
            self._health.clear()

    def _host_lock(self, host: str) -> threading.Lock:
        with self._lock:
            lock = self._host_locks.get(host)
            if lock is None:
                lock = threading.Lock()
                self._host_locks[host] = lock
            return lock

    def order(self, host: str) -> list[str]:
        host = str(host or "").strip().lower().rstrip(".")
        if host not in AUTH_HOSTS:
            return []

        now = time.monotonic()
        with self._lock:
            cached = self._pools.get(host)
            ttl = POOL_TTL if cached and cached[1] else NEGATIVE_TTL
            if cached and now - cached[0] < ttl:
                pool = list(cached[1])
            else:
                pool = None

        if pool is None:
            # Один запрос на хост, даже если несколько потоков одновременно
            # упёрлись в один и тот же адрес.
            with self._host_lock(host):
                with self._lock:
                    cached = self._pools.get(host)
                    ttl = POOL_TTL if cached and cached[1] else NEGATIVE_TTL
                    if cached and time.monotonic() - cached[0] < ttl:
                        pool = list(cached[1])
                if pool is None:
                    resolved = _resolve_pool(host)
                    with self._lock:
                        self._pools[host] = (time.monotonic(), resolved)
                    pool = list(resolved)

        if not pool:
            return []

        with self._lock:
            health = dict(self._health)
        now = time.monotonic()

        def rank(ip: str) -> tuple[int, float]:
            state = health.get((host, ip))
            if state is None:
                return (1, 0.0)
            ok, at = state
            if ok:
                return (0, -at)
            if now - at >= FAIL_RECHECK:
                return (1, 0.0)
            return (2, at)

        pool.sort(key=rank)
        return pool[:MAX_ADDRESSES]

    def mark(self, host: str, ip: str, ok: bool) -> None:
        host = str(host or "").strip().lower().rstrip(".")
        with self._lock:
            self._health[(host, ip)] = (ok, time.monotonic())

    def snapshot(self, host: str) -> list[dict[str, object]]:
        """Состояние пула для диагностики (без сетевых запросов)."""
        host = str(host or "").strip().lower().rstrip(".")
        with self._lock:
            cached = self._pools.get(host)
            pool = list(cached[1]) if cached else []
            health = dict(self._health)
        result: list[dict[str, object]] = []
        for ip in pool:
            state = health.get((host, ip))
            result.append(
                {
                    "ip": ip,
                    "ok": None if state is None else bool(state[0]),
                    "checked_age": None
                    if state is None
                    else int(time.monotonic() - state[1]),
                }
            )
        return result
