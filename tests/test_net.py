import hashlib
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from launcher.config import Config
from launcher.net import (
    DEFAULT_MIRROR,
    MIRROR_BMCLAPI,
    MIRROR_MILLIDA,
    HttpClient,
    HttpStatusError,
    NetworkError,
    _PinnedHTTPSHandler,
    mirror_kind,
    mirror_url,
)
from launcher.paths import Paths
from launcher.tasks import TaskCancelled


class Handler(BaseHTTPRequestHandler):
    hits = 0

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        Handler.hits += 1
        if self.path == "/file":
            body = b"hello world"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/json":
            body = json.dumps({"name": "Steve", "value": 42}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/missing":
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()


class HttpClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = Paths(Path(self.tmp.name) / "ROOT")
        self.paths.prepare()
        self.http = HttpClient(self.paths, "MLLauncherTest/1.0", retries=1)
        Handler.hits = 0
        self.addCleanup(self.tmp.cleanup)

    def test_download_with_sha1(self):
        dest = self.paths.temp / "file.bin"
        progress = []
        self.http.download(
            f"{self.base}/file", dest,
            sha1=hashlib.sha1(b"hello world").hexdigest(),
            size=11,
            progress=lambda done, total: progress.append((done, total)),
        )
        self.assertEqual(dest.read_bytes(), b"hello world")
        self.assertFalse(dest.with_name(dest.name + ".part").exists())
        self.assertEqual(progress[-1], (11, 11))

    def test_download_skips_valid_file(self):
        dest = self.paths.temp / "file.bin"
        dest.write_bytes(b"hello world")
        self.http.download(f"{self.base}/file", dest,
                           sha1=hashlib.sha1(b"hello world").hexdigest())
        self.assertEqual(Handler.hits, 0)

    def test_download_rejects_bad_hash(self):
        dest = self.paths.temp / "bad.bin"
        with self.assertRaises(NetworkError):
            self.http.download(f"{self.base}/file", dest, sha1="0" * 40)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.with_name(dest.name + ".part").exists())

    def test_get_json(self):
        data = self.http.get_json(f"{self.base}/json")
        self.assertEqual(data["name"], "Steve")
        self.assertEqual(data["value"], 42)

    def test_http_error(self):
        with self.assertRaises(HttpStatusError) as ctx:
            self.http.request("GET", f"{self.base}/missing")
        self.assertEqual(ctx.exception.status, 404)

    def test_download_outside_root_rejected(self):
        with self.assertRaises(ValueError):
            self.http.download(f"{self.base}/file", Path(self.tmp.name) / "outside.bin")

    def test_mirror_url_mapping(self):
        base = MIRROR_BMCLAPI
        self.assertEqual(
            mirror_url("https://libraries.minecraft.net/org/lwjgl/lwjgl/3.3.2/lwjgl-3.3.2.jar", base),
            f"{base}/maven/org/lwjgl/lwjgl/3.3.2/lwjgl-3.3.2.jar",
        )
        self.assertEqual(
            mirror_url("https://resources.download.minecraft.net/ab/abcdef", base),
            f"{base}/assets/ab/abcdef",
        )
        self.assertEqual(
            mirror_url("https://maven.minecraftforge.net/net/minecraftforge/forge/maven-metadata.xml", base),
            f"{base}/maven/net/minecraftforge/forge/maven-metadata.xml",
        )
        self.assertEqual(
            mirror_url("https://maven.neoforged.net/releases/net/neoforged/neoforge/20.4.237/x.jar", base),
            f"{base}/maven/net/neoforged/neoforge/20.4.237/x.jar",
        )
        self.assertEqual(
            mirror_url("https://meta.fabricmc.net/v2/versions/loader/1.20.1", base),
            f"{base}/fabric-meta/v2/versions/loader/1.20.1",
        )
        self.assertEqual(
            mirror_url("https://piston-data.mojang.com/v1/objects/aa/client.jar", base),
            f"{base}/v1/objects/aa/client.jar",
        )

    def test_mirror_url_ignores_non_mirrorable(self):
        self.assertIsNone(mirror_url("https://api.modrinth.com/v2/search", MIRROR_BMCLAPI))
        self.assertIsNone(mirror_url("https://login.microsoftonline.com/token"))
        self.assertEqual(
            mirror_url("https://libraries.minecraft.net/a.jar", "https://mirror.example/base/"),
            "https://mirror.example/base/maven/a.jar",
        )

    def test_millida_proxy_mapping(self):
        self.assertEqual(mirror_kind(MIRROR_MILLIDA), "proxy")
        self.assertEqual(mirror_kind(MIRROR_BMCLAPI), "prefix")
        self.assertEqual(
            mirror_url(
                "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json",
                MIRROR_MILLIDA,
            ),
            f"{MIRROR_MILLIDA}/launcher/dl?url="
            "https%3A%2F%2Fpiston-meta.mojang.com%2Fmc%2Fgame%2Fversion_manifest_v2.json",
        )
        self.assertEqual(
            mirror_url("https://api.modrinth.com/v2/search?limit=20", MIRROR_MILLIDA),
            f"{MIRROR_MILLIDA}/launcher/mr/v2/search?limit=20",
        )
        self.assertEqual(
            mirror_url("https://resources.download.minecraft.net/ab/abcdef", MIRROR_MILLIDA),
            f"{MIRROR_MILLIDA}/launcher/dl?url="
            "https%3A%2F%2Fresources.download.minecraft.net%2Fab%2Fabcdef",
        )
        self.assertEqual(
            mirror_url(
                "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21/jre.zip",
                MIRROR_MILLIDA,
            ),
            f"{MIRROR_MILLIDA}/launcher/dl?url="
            "https%3A%2F%2Fgithub.com%2Fadoptium%2Ftemurin21-binaries%2Freleases%2Fdownload"
            "%2Fjdk-21%2Fjre.zip",
        )
        # Сессии и чужие GitHub-репозитории не проксируются.
        self.assertIsNone(
            mirror_url("https://sessionserver.mojang.com/session/minecraft/profile/x", MIRROR_MILLIDA)
        )
        self.assertIsNone(
            mirror_url("https://github.com/someone/tool/releases/download/v1/tool.exe", MIRROR_MILLIDA)
        )

    def test_source_candidates_follow_mode(self):
        config = Config(self.paths.config_file)
        http = HttpClient(self.paths, "test", retries=1, config=config)
        url = "https://libraries.minecraft.net/a.jar"
        # По умолчанию используется только официальный источник.
        self.assertEqual(http._candidates(url), [(url, False, True)])

        config.patch_section("network", {"download_source": "auto"})
        http._prefer_mirror = None
        candidates = http._candidates(url)
        self.assertEqual(candidates[0][1], True)
        self.assertEqual(candidates[-1], (url, False, True))
        # В авто-режиме перебираются оба встроенных зеркала и официальный адрес.
        self.assertIn((f"{MIRROR_BMCLAPI}/maven/a.jar", True, True), candidates)
        self.assertIn(
            (mirror_url(url, MIRROR_MILLIDA), True, True), candidates
        )

        config.patch_section("network", {"download_source": "official"})
        self.assertEqual(http._candidates(url), [(url, False, True)])

        config.patch_section("network", {"download_source": "mirror"})
        candidates = http._candidates(url)
        self.assertTrue(candidates)
        self.assertTrue(all(item[1] for item in candidates))
        self.assertIn((f"{MIRROR_BMCLAPI}/maven/a.jar", True, True), candidates)

        config.patch_section("network", {"download_source": "auto"})
        http._prefer_mirror = False
        self.assertEqual(http._candidates(url)[0][1], False)

    def test_failed_mirror_is_demoted_for_session(self):
        config = Config(self.paths.config_file)
        config.patch_section(
            "network", {"download_source": "auto", "mirror": MIRROR_MILLIDA}
        )
        http = HttpClient(self.paths, "test", retries=1, config=config)
        lib = "https://libraries.minecraft.net/a.jar"
        self.assertEqual(http._ordered_bases()[0], MIRROR_MILLIDA)

        # Сетевой отказ переводит зеркало в конец, чтобы не ждать его на
        # каждом следующем файле.
        http._note_unreachable(mirror_url(lib, MIRROR_MILLIDA), True)
        self.assertEqual(http._ordered_bases()[-1], MIRROR_MILLIDA)
        self.assertNotEqual(
            http._candidates(lib)[0][0], mirror_url(lib, MIRROR_MILLIDA)
        )

        # Успешный ответ возвращает зеркало в строй.
        http._note_success(mirror_url(lib, MIRROR_MILLIDA), True, True)
        self.assertEqual(http._ordered_bases()[0], MIRROR_MILLIDA)

    def test_assets_prefer_prefix_mirror_in_auto(self):
        config = Config(self.paths.config_file)
        config.patch_section(
            "network", {"download_source": "auto", "mirror": MIRROR_MILLIDA}
        )
        http = HttpClient(self.paths, "test", retries=1, config=config)
        asset = "https://resources.download.minecraft.net/ab/abcdef"
        self.assertTrue(
            http._candidates(asset)[0][0].startswith(MIRROR_BMCLAPI),
            "массовые assets должны идти через BMCLAPI, а не через прокси Millida",
        )

    def test_auto_falls_back_to_second_source(self):
        self.http._candidates = lambda url: [
            (f"{self.base}/missing", True, True),
            (f"{self.base}/file", False, True),
        ]
        self.assertEqual(
            self.http.request("GET", "https://piston-meta.mojang.com/test"),
            b"hello world",
        )

    def test_download_falls_back_to_second_source(self):
        dest = self.paths.temp / "fallback.bin"
        self.http._candidates = lambda url: [
            (f"{self.base}/missing", True, True),
            (f"{self.base}/file", False, True),
        ]
        self.http.download(
            "https://piston-meta.mojang.com/client.jar",
            dest,
            sha1=hashlib.sha1(b"hello world").hexdigest(),
            size=11,
        )
        self.assertEqual(dest.read_bytes(), b"hello world")


    def test_opener_uses_pinned_https_handler(self):
        handlers = [
            handler
            for handler in self.http._opener().handlers
            if isinstance(handler, _PinnedHTTPSHandler)
        ]
        self.assertEqual(len(handlers), 1)

    def test_mirror_hint_after_repeated_official_failures(self):
        config = Config(self.paths.config_file)
        http = HttpClient(self.paths, "test", retries=1, config=config)
        self.assertIsNone(http.mirror_hint())

        http._note_official_failure(False, True)
        self.assertIsNone(http.mirror_hint())
        http._note_official_failure(False, True)
        hint = http.mirror_hint()
        self.assertIsNotNone(hint)
        self.assertEqual(hint["failures"], 2)
        self.assertEqual(hint["reason"], "official_unreachable")
        self.assertTrue(hint["mirror"].startswith("https://"))

        http.dismiss_mirror_hint()
        self.assertIsNone(http.mirror_hint())

        # В режиме auto подсказка не нужна: зеркало и так пробуется.
        http._note_official_failure(False, True)
        http._note_official_failure(False, True)
        config.patch_section("network", {"download_source": "auto"})
        self.assertIsNone(http.mirror_hint())

    def test_mirror_hint_ignores_mirror_and_unmirrorable_failures(self):
        config = Config(self.paths.config_file)
        http = HttpClient(self.paths, "test", retries=1, config=config)
        http._note_official_failure(True, True)   # отказ зеркала
        http._note_official_failure(False, False)  # адрес нельзя зеркалировать
        self.assertIsNone(http.mirror_hint())

    def test_official_success_resets_mirror_hint(self):
        config = Config(self.paths.config_file)
        http = HttpClient(self.paths, "test", retries=1, config=config)
        http._note_official_failure(False, True)
        http._note_official_failure(False, True)
        self.assertIsNotNone(http.mirror_hint())
        http._note_official_success(True)
        self.assertIsNone(http.mirror_hint())

    def test_download_failures_raise_mirror_hint(self):
        dest = self.paths.temp / "broken.bin"
        self.http._candidates = lambda url: [(f"{self.base}/boom", False, True)]
        for _ in range(2):
            with self.assertRaises(HttpStatusError):
                self.http.download("https://piston-meta.mojang.com/client.jar", dest)
        self.assertIsNotNone(self.http.mirror_hint())

    def test_download_cancel_removes_partial_file(self):
        dest = self.paths.temp / "cancel.bin"
        state = {"calls": 0}

        def guard():
            state["calls"] += 1
            if state["calls"] >= 2:
                raise TaskCancelled()

        with self.assertRaises(TaskCancelled):
            self.http.download(f"{self.base}/file", dest, guard=guard)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.with_name(dest.name + ".part").exists())

    def test_download_many_stops_on_cancel(self):
        dests = [self.paths.temp / f"cancel-{i}.bin" for i in range(6)]

        def guard():
            raise TaskCancelled()

        with self.assertRaises(TaskCancelled):
            self.http.download_many(
                [{"url": f"{self.base}/file", "dest": str(dest)} for dest in dests],
                concurrency=2,
                guard=guard,
            )

    def test_download_guard_is_optional(self):
        dest = self.paths.temp / "plain.bin"
        self.http.download(f"{self.base}/file", dest)
        self.assertTrue(dest.is_file())

    def test_test_sources_uses_temporary_overrides(self):
        calls = []

        def fake_probe(url, timeout, reachable=False):
            calls.append(url)
            return {"ok": True, "status": 200, "ms": 1}

        self.http._probe = fake_probe
        result = self.http.test_sources(
            overrides={"mirror": "https://mirror.example/", "download_source": "mirror"}
        )
        self.assertEqual(result["mode"], "mirror")
        self.assertEqual(result["mirror_url"], "https://mirror.example")
        self.assertTrue(any(url.startswith("https://mirror.example") for url in calls))
        self.assertEqual(result["mirror"]["ok"], True)
        # Проверяются все встроенные зеркала, а не только выбранное.
        mirror_urls = {item["url"] for item in result["mirrors"]}
        self.assertIn(MIRROR_BMCLAPI, mirror_urls)
        self.assertIn(MIRROR_MILLIDA, mirror_urls)
        self.assertIn("https://mirror.example", mirror_urls)
        auth_ids = {item["id"] for item in result["auth"]}
        self.assertIn("microsoft", auth_ids)
        self.assertIn("minecraft", auth_ids)
        self.assertIsNone(self.http._override_network)
        # После проверки настройки снова берутся из конфига.
        self.assertEqual(self.http.mirror_base(), DEFAULT_MIRROR)


if __name__ == "__main__":
    unittest.main()
