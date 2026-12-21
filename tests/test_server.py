import base64
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from launcher.app import App
from launcher.net import DEFAULT_MIRROR
from launcher.server import ServerState, _apply_pack_icon, make_handler


def png_texture(width: int, height: int) -> bytes:
    header = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )
    return header + b"x" * 200


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "ROOT"
        self.addCleanup(self.tmp.cleanup)
        self.app = App(self.root)
        state = ServerState(self.app)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        self.server.shutdown()
        self.server.server_close()

    # ------------------------------------------------------------- helpers
    def request(self, method, path, payload=None, headers=None):
        data = None
        hdrs = dict(headers or {})
        if payload is not None:
            data = json.dumps(payload).encode()
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                return resp.status, raw, resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers

    def json(self, method, path, payload=None, headers=None):
        status, raw, _ = self.request(method, path, payload, headers)
        return status, json.loads(raw.decode() or "{}")

    def raw(self, method, path, data, headers=None):
        req = urllib.request.Request(self.base + path, data=data, headers=dict(headers or {}), method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    # --------------------------------------------------------------- tests
    def test_static_index(self):
        status, raw, headers = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"ML Launcher", raw)
        self.assertIn(b'id="brandMark"', raw)
        self.assertIn(b'id="brandName"', raw)
        self.assertNotIn(b'<div class="brand-mark">ML</div>', raw)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("Content-Security-Policy", headers)
        csp = headers["Content-Security-Policy"]
        self.assertIn("frame-src", csp)
        self.assertIn("https://www.youtube.com", csp)
        self.assertIn("https://www.youtube-nocookie.com", csp)
        self.assertIn("script-src 'self'", csp)

    def test_static_icon(self):
        status, raw, headers = self.request("GET", "/static/icon.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertTrue(raw.startswith(b"\x89PNG"))

        status, raw, headers = self.request("GET", "/static/icon.ico")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/x-icon")
        self.assertEqual(raw[:4], b"\x00\x00\x01\x00")

        index = self.request("GET", "/")[1]
        self.assertIn(b'href="/static/icon.png"', index)

    def test_static_css_background_does_not_repeat(self):
        status, raw, _ = self.request("GET", "/static/style.css")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8")
        # Иначе градиент фона повторялся на каждом экране при прокрутке.
        self.assertIn("background-repeat: no-repeat", text)
        self.assertIn("background-attachment: fixed", text)
        # Иконка проекта в карточке задачи должна обрезаться по размеру.
        self.assertIn(".task-card .task-icon", text)
        self.assertIn(".steam-summary", text)
        self.assertIn(".pack-code-box", text)
        self.assertIn(".dropdown.dropdown-down", text)
        self.assertIn(".profile-card.menu-open", text)
        self.assertIn(".settings-details", text)
        self.assertIn(".color-details", text)
        self.assertIn(".pack-code-preview-list", text)
        self.assertIn(".toast-action", text)

    def test_static_vendor_markdown_libs(self):
        for name in ("marked.min.js", "purify.min.js"):
            status, raw, _ = self.request("GET", f"/static/vendor/{name}")
            self.assertEqual(status, 200)
            self.assertGreater(len(raw), 1000)
        index = self.request("GET", "/")[1]
        self.assertIn(b"marked.min.js", index)
        self.assertIn(b"purify.min.js", index)

    def test_static_js_has_utf8_glyphs(self):
        status, raw, headers = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("charset=utf-8", headers["Content-Type"])
        text = raw.decode("utf-8")
        self.assertIn('class="pick-arrow">→<', text)
        self.assertIn('data-modal-close aria-label="close">×<', text)
        self.assertIn('el("brandName")', text)
        self.assertNotIn("в†", text)
        # Отмена и импорт: в статике должны быть обработчики
        self.assertIn("data-task-cancel", text)
        self.assertIn("S.importBusy", text)
        self.assertIn("pollRunning", text)
        self.assertIn("startRunningPoll", text)
        self.assertIn("data-dock-toggle", text)
        self.assertIn("data-task-dismiss", text)
        self.assertIn("toast-close", text)
        self.assertIn("data-theme", text)
        self.assertIn("applyTheme", text)
        self.assertIn("enhanceSegmented", text)
        # Уведомления о задачах: имя проекта, иконка и подпись типа ресурса.
        self.assertIn("t-title-wrap", text)
        self.assertIn("task.clientName", text)
        self.assertIn("mods.install_started_resourcepack", text)
        self.assertIn("mods.install_started_shader", text)
        # Код сборки и Steam: разметка и вызовы API.
        self.assertIn("pack-code/install", text)
        self.assertIn("openSteamModal", text)
        self.assertIn("steam/prepare", text)
        self.assertIn("dropdown-down", text)
        self.assertIn("menu-open", text)
        self.assertIn("settings-details", text)
        self.assertIn("packPreviewInstall", text)
        self.assertIn("data-toast-update", text)
        self.assertIn("data-toast-apply", text)
        self.assertIn("showUpdateNotification", text)

    def test_steam_endpoints(self):
        self.app.steam.status = lambda: {
            "running": True, "path": "", "platform": "win32",
            "supported": True, "primary": "windows",
        }
        self.app.steam.launch = lambda: {
            "launched": True, "steam": self.app.steam.status(),
        }
        status, data = self.json("GET", "/api/steam")
        self.assertEqual(status, 200)
        self.assertTrue(data["steam"]["running"])
        status, data = self.json("POST", "/api/steam/launch", {})
        self.assertEqual(status, 200)
        self.assertTrue(data["launched"])

        profile = self.app.profiles.create({
            "name": "Steam pack", "mc_version": "1.20.1",
            "loader": "fabric", "loader_version": "0.15.0",
        })
        self.app.steam.profile_status = lambda profile_id: {
            "profile": {"id": profile_id, "name": "Steam pack"},
            "steam": self.app.steam.status(),
            "e4steam": True, "fabric_api": True,
            "requires_fabric_api": True, "loader_supported": True, "ready": True,
        }
        status, data = self.json("GET", f"/api/profiles/{profile['id']}/steam")
        self.assertEqual(status, 200)
        self.assertTrue(data["ready"])

    def test_pack_code_endpoints(self):
        profile = self.app.profiles.create({
            "name": "Code Pack", "mc_version": "1.20.1",
            "loader": "forge", "loader_version": "47.2.0",
        })
        data = self.app.profiles.get(profile["id"])
        data["mods"] = [{
            "provider": "modrinth", "project_id": "sodium", "version_id": "v1",
            "kind": "mod", "file": "mods/sodium.jar", "filename": "sodium.jar",
        }]
        self.app.profiles.save(data)

        status, built = self.json("GET", f"/api/profiles/{profile['id']}/pack-code")
        self.assertEqual(status, 200)
        self.assertTrue(built["code"].startswith("MLP1:"))
        self.assertEqual(built["manifest"]["mods"], 1)

        status, preview = self.json("POST", "/api/pack-code/preview", {"code": built["code"]})
        self.assertEqual(status, 200)
        self.assertEqual(preview["manifest"]["name"], "Code Pack")
        self.assertEqual(preview["manifest"]["mods"], 1)
        self.assertEqual(len(preview["mods"]), 1)
        self.assertEqual(preview["mods"][0]["filename"], "sodium.jar")

        status, error = self.json("POST", "/api/pack-code/preview", {"code": "bad"})
        self.assertEqual(status, 400)

    def test_version_is_consistent_across_endpoints(self):
        from launcher import USER_AGENT, __version__

        status, data = self.json("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["version"], __version__)
        self.assertIn(f"MLLauncher/{__version__}", USER_AGENT)
        status, data = self.json("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(data["app"]["version"], __version__)
        status, _, headers = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn(f"MLLauncher/{__version__}", headers.get("Server", ""))

    def test_bootstrap(self):
        status, data = self.json("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(data["language"], "ru")
        self.assertEqual(data["app"]["root"], str(self.root))
        self.assertIn("profiles.launch", data["translations"])
        self.assertIn("accounts.switch", data["translations"])
        self.assertIn("accounts.switch_current", data["translations"])
        self.assertIn("accounts.guest_name", data["translations"])
        self.assertEqual([l["code"] for l in data["languages"]], ["ru", "en"])
        self.assertEqual(data["profiles"], [])
        self.assertIn("settings.network", data["translations"])
        self.assertEqual(data["config"]["network"]["download_source"], "official")
        self.assertIn("network_hint", data)

    def test_network_hint_endpoint(self):
        status, data = self.json("GET", "/api/network/hint")
        self.assertEqual(status, 200)
        self.assertIsNone(data["suggestion"])

        self.app.http._note_official_failure(False, True)
        status, data = self.json("GET", "/api/network/hint")
        self.assertIsNone(data["suggestion"])
        self.app.http._note_official_failure(False, True)
        status, data = self.json("GET", "/api/network/hint")
        self.assertEqual(status, 200)
        suggestion = data["suggestion"]
        self.assertIsNotNone(suggestion)
        self.assertEqual(suggestion["failures"], 2)
        self.assertTrue(suggestion["mirror"].startswith("https://"))
        self.assertTrue(suggestion["mirrors"])

        status, data = self.json("POST", "/api/network/hint", {"action": "dismiss"})
        self.assertEqual(status, 200)
        self.assertIsNone(data["suggestion"])
        self.assertIsNone(self.app.http.mirror_hint())

    def test_network_hint_cleared_after_source_switch(self):
        self.app.http._note_official_failure(False, True)
        self.app.http._note_official_failure(False, True)
        self.assertIsNotNone(self.app.http.mirror_hint())
        status, data = self.json("POST", "/api/settings", {
            "network": {"download_source": "mirror"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["network"]["download_source"], "mirror")
        self.assertIsNone(self.app.http.mirror_hint())

    def test_source_switch_applies_immediately(self):
        url = "https://libraries.minecraft.net/a.jar"
        self.app.http._prefer_mirror = True

        status, data = self.json("POST", "/api/settings", {
            "network": {"download_source": "mirror"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["network"]["download_source"], "mirror")
        self.assertTrue(self.app.http._candidates(url)[0][1])

        status, data = self.json("POST", "/api/settings", {
            "network": {"download_source": "official"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["network"]["download_source"], "official")
        self.assertEqual(self.app.http._candidates(url), [(url, False, True)])
        # Смена источника сбрасывает выбранный ранее «предпочтительный» источник.
        self.assertIsNone(self.app.http._prefer_mirror)

    def test_glass_theme_setting(self):
        status, data = self.json("POST", "/api/settings", {"ui": {"glass": True}})
        self.assertEqual(status, 200)
        self.assertTrue(data["config"]["ui"]["glass"])
        _, boot = self.json("GET", "/api/bootstrap")
        self.assertTrue(boot["config"]["ui"]["glass"])
        cfg = json.loads((self.root / "launcher_config.json").read_text("utf-8"))
        self.assertTrue(cfg["ui"]["glass"])

        status, data = self.json("POST", "/api/settings", {"ui": {"glass": False}})
        self.assertEqual(status, 200)
        self.assertFalse(data["config"]["ui"]["glass"])

    def test_account_skin_and_cape_change_routes(self):
        account = self.app.accounts.add_offline("Steve")
        seen = {}
        self.app.accounts.set_skin = lambda acc, image, variant: seen.update(
            skin=(image, variant)
        ) or {"ok": True}
        self.app.accounts.set_cape = lambda acc, cape_id: seen.update(
            cape=cape_id
        ) or {"ok": True}
        self.app.accounts.capes = lambda acc: [{
            "id": "cape-1", "alias": "Migrator", "url": "https://cdn/cape.png",
            "active": True,
        }]

        skin = png_texture(64, 64)
        status, data = self.json("POST", f"/api/accounts/{account['id']}/skin", {
            "image": base64.b64encode(skin).decode(), "variant": "slim",
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(seen["skin"], (skin, "slim"))

        status, data = self.json("POST", f"/api/accounts/{account['id']}/cape", {
            "cape_id": "cape-1",
        })
        self.assertEqual(status, 200)
        self.assertEqual(seen["cape"], "cape-1")

        status, data = self.json("GET", f"/api/accounts/{account['id']}/capes")
        self.assertEqual(status, 200)
        self.assertEqual(data["capes"][0]["alias"], "Migrator")

        status, data = self.json("POST", f"/api/accounts/{account['id']}/skin", {
            "image": "not-base64!!!", "variant": "classic",
        })
        self.assertEqual(status, 400)

    def test_palette_setting(self):
        status, data = self.json("POST", "/api/settings", {"ui": {"palette": "ocean"}})
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["ui"]["palette"], "ocean")
        _, boot = self.json("GET", "/api/bootstrap")
        self.assertEqual(boot["config"]["ui"]["palette"], "ocean")
        cfg = json.loads((self.root / "launcher_config.json").read_text("utf-8"))
        self.assertEqual(cfg["ui"]["palette"], "ocean")

        # Тема и палитра хранятся независимо.
        self.json("POST", "/api/settings", {"ui": {"glass": True}})
        _, boot = self.json("GET", "/api/bootstrap")
        self.assertTrue(boot["config"]["ui"]["glass"])
        self.assertEqual(boot["config"]["ui"]["palette"], "ocean")

        # Неизвестная палитра не сохраняется.
        self.json("POST", "/api/settings", {"ui": {"palette": "neon"}})
        _, boot = self.json("GET", "/api/bootstrap")
        self.assertEqual(boot["config"]["ui"]["palette"], "ocean")

        status, data = self.json("POST", "/api/settings", {
            "ui": {"palette": "custom", "accent": "#12AB34"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["ui"]["palette"], "custom")
        self.assertEqual(data["config"]["ui"]["accent"], "#12ab34")

        # Некорректный HEX не заменяет сохранённый цвет.
        self.json("POST", "/api/settings", {"ui": {"accent": "red"}})
        _, boot = self.json("GET", "/api/bootstrap")
        self.assertEqual(boot["config"]["ui"]["accent"], "#12ab34")

        status, data = self.json("POST", "/api/settings", {
            "ui": {"accent_left": "#112233", "accent_right": "#445566"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["ui"]["accent_left"], "#112233")
        self.assertEqual(data["config"]["ui"]["accent_right"], "#445566")
        self.assertEqual(data["config"]["ui"]["accent"], "#12ab34")

    def test_pack_details_route(self):
        self.app.mods.pack_details = lambda provider, project_id: {
            "provider": provider, "id": project_id, "name": "Pack",
        }
        status, data = self.json("GET", "/api/packs/modrinth/abc")
        self.assertEqual(status, 200)
        self.assertEqual(data["pack"]["name"], "Pack")

        status, data = self.json("GET", "/api/packs/unknown/abc")
        self.assertEqual(status, 400)

    def test_language_switch_is_persisted(self):
        status, data = self.json("POST", "/api/settings/language", {"language": "en"})
        self.assertEqual(status, 200)
        self.assertEqual(data["language"], "en")
        self.assertEqual(data["translations"]["profiles.launch"], "Play")
        cfg = json.loads((self.root / "launcher_config.json").read_text("utf-8"))
        self.assertEqual(cfg["language"], "en")
        status, again = self.json("GET", "/api/i18n?lang=en")
        self.assertEqual(again["translations"]["profiles.launch"], "Play")

    def test_unknown_language_rejected(self):
        status, data = self.json("POST", "/api/settings/language", {"language": "xx"})
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_settings_update(self):
        status, data = self.json("POST", "/api/settings", {
            "memory": {"xms": "1G", "xmx": "8G"},
            "window": {"width": 1600, "height": 900},
            "downloads": {"concurrency": 4},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["memory"]["xmx"], "8G")
        self.assertEqual(data["config"]["window"]["width"], 1600)
        self.assertEqual(self.app.config.get("downloads")["concurrency"], 4)

    def test_network_settings_and_test_endpoint(self):
        status, data = self.json("POST", "/api/settings", {
            "network": {
                "download_source": "mirror",
                "mirror": "https://mirror.example/",
                "proxy": "http://127.0.0.1:8080",
            },
        })
        self.assertEqual(status, 200)
        network = data["config"]["network"]
        self.assertEqual(network["download_source"], "mirror")
        self.assertEqual(network["mirror"], "https://mirror.example")
        self.assertEqual(network["proxy"], "http://127.0.0.1:8080")

        seen = {}

        def fake_test(timeout=10, overrides=None):
            seen["overrides"] = overrides
            return {
                "mode": "mirror",
                "official": {"ok": False, "status": None, "ms": 1, "error": "blocked"},
                "mirror": {"ok": True, "status": 200, "ms": 20},
                "mirror_url": "https://mirror.example",
            }

        self.app.http.test_sources = fake_test
        status, data = self.json("GET", "/api/network/test")
        self.assertEqual(status, 200)
        self.assertTrue(data["mirror"]["ok"])
        self.assertFalse(data["official"]["ok"])

        status, data = self.json("POST", "/api/network/test", {
            "network": {"mirror": "https://mirror2.example/", "proxy": ""},
        })
        self.assertEqual(status, 200)
        self.assertEqual(seen["overrides"], {
            "mirror": "https://mirror2.example",
            "proxy": "",
        })

        status, data = self.json("POST", "/api/network/test", {
            "network": {"mirror": "ftp://bad.example"},
        })
        self.assertEqual(status, 400)

    def test_network_settings_reject_bad_addresses(self):
        status, data = self.json("POST", "/api/settings", {
            "network": {"mirror": "ftp://example.com"},
        })
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_account_avatar_endpoint(self):
        account = self.app.accounts.add_offline("Steve")
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 200
        self.app.http.request = lambda *args, **kwargs: png
        status, raw, headers = self.request("GET", f"/api/accounts/{account['id']}/avatar")
        self.assertEqual(status, 200)
        self.assertEqual(raw, png)
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertTrue((self.app.paths.avatars / (account["uuid"].replace("-", "") + ".png")).is_file())

    def test_account_skin_and_cape_endpoints(self):
        account = self.app.accounts.add_offline("Steve")
        skin = png_texture(64, 64)
        cape = png_texture(64, 32)

        def request(method, url, **kwargs):
            if "mc-heads.net/skin/" in url:
                return skin
            if "mc-heads.net/cape/" in url:
                return cape
            raise RuntimeError("unexpected url")

        self.app.http.request = request
        status, raw, headers = self.request("GET", f"/api/accounts/{account['id']}/skin")
        self.assertEqual(status, 200)
        self.assertEqual(raw, skin)
        self.assertEqual(headers["Content-Type"], "image/png")

        status, raw, headers = self.request("GET", f"/api/accounts/{account['id']}/cape")
        self.assertEqual(status, 200)
        self.assertEqual(raw, cape)
        self.assertEqual(headers["Content-Type"], "image/png")

        key = account["uuid"].replace("-", "")
        self.assertTrue((self.app.paths.skins / f"{key}.png").is_file())
        self.assertTrue((self.app.paths.capes / f"{key}.png").is_file())

    def test_missing_cape_endpoint_returns_404(self):
        account = self.app.accounts.add_offline("Alex")
        self.app.http.request = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("no network"))
        status, raw, _ = self.request("GET", f"/api/accounts/{account['id']}/cape")
        self.assertEqual(status, 404)

    def test_task_logs_visible_while_running(self):
        release = threading.Event()

        def work(task):
            task.log("step-1")
            release.wait(5)
            task.log("step-2")
            return {}

        task = self.app.tasks.submit("test", "Live", work)
        self.addCleanup(release.set)
        logs = []
        deadline = time.time() + 5
        while time.time() < deadline:
            status, data = self.json("GET", f"/api/tasks/{task.id}")
            logs = data["task"]["logs"]
            if "step-1" in logs:
                break
            time.sleep(0.02)
        self.assertIn("step-1", logs)
        self.assertNotIn("step-2", logs)
        release.set()
        deadline = time.time() + 5
        while time.time() < deadline:
            status, data = self.json("GET", f"/api/tasks/{task.id}")
            if data["task"]["status"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(data["task"]["status"], "done")
        self.assertIn("step-2", data["task"]["logs"])

    def test_profile_crud_via_api(self):
        self.app.profiles.install = lambda profile_id, task: (_ for _ in ()).throw(
            RuntimeError("network disabled in test")
        )
        status, data = self.json("POST", "/api/profiles", {
            "name": "Pack", "mc_version": "1.20.1",
        })
        self.assertEqual(status, 200)
        profile_id = data["profile"]["id"]
        status, listing = self.json("GET", "/api/profiles")
        self.assertEqual(len(listing["profiles"]), 1)
        self.assertEqual(listing["profiles"][0]["name"], "Pack")

        status, updated = self.json("PUT", f"/api/profiles/{profile_id}", {"name": "Renamed"})
        self.assertEqual(updated["profile"]["name"], "Renamed")

        status, removed = self.json("DELETE", f"/api/profiles/{profile_id}")
        self.assertEqual(status, 200)
        self.assertFalse((self.root / "profiles" / profile_id).exists())

    def test_profile_path_escape_rejected(self):
        status, data = self.json("GET", "/api/profiles/..%2F..%2Fetc")
        self.assertIn(status, (400, 404))

    def test_exports_listing(self):
        (self.root / "exports" / "pack.zip").write_bytes(b"PK")
        status, data = self.json("GET", "/api/exports")
        self.assertEqual(status, 200)
        self.assertEqual(data["exports"][0]["file"], "pack.zip")

    def test_exports_listing_includes_mrpack(self):
        (self.root / "exports" / "pack.zip").write_bytes(b"PK")
        (self.root / "exports" / "pack.mrpack").write_bytes(b"MRPACK")
        status, data = self.json("GET", "/api/exports")
        self.assertEqual(status, 200)
        by_name = {item["file"]: item for item in data["exports"]}
        self.assertEqual(set(by_name), {"pack.zip", "pack.mrpack"})
        self.assertEqual(by_name["pack.mrpack"]["format"], "mrpack")
        self.assertEqual(by_name["pack.zip"]["format"], "zip")

    def test_modrinth_categories_and_versions_routes(self):
        class ApiHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                if url.endswith("/tag/category"):
                    return [
                        {"name": "optimization", "project_type": "mod", "header": "performance"},
                        {"name": "adventure", "project_type": "modpack", "header": "adventure"},
                    ]
                if "/projects?ids=" in url:
                    return []
                if url.endswith("/project/sodium/version"):
                    return [{
                        "id": "v1", "name": "Sodium 1", "version_number": "1.0",
                        "version_type": "release", "game_versions": ["1.20.1"],
                        "loaders": ["fabric"], "files": [], "dependencies": [],
                    }]
                raise AssertionError(url)

        self.app.http = ApiHttp()
        status, data = self.json("GET", "/api/mods/categories?kind=mod")
        self.assertEqual(status, 200)
        self.assertEqual([item["name"] for item in data["categories"]], ["optimization"])

        status, data = self.json(
            "GET",
            "/api/mods/modrinth/sodium/versions?kind=mod&mc=1.20.1&loader=fabric&compatible=1",
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["versions"][0]["id"], "v1")

        status, data = self.json("GET", "/api/mods/curseforge/1/versions?kind=mod")
        self.assertEqual(status, 200)
        self.assertFalse(data["supported"])

    def test_export_mrpack_route_and_download(self):
        profile = self.app.profiles.create({
            "name": "Pack", "mc_version": "1.20.1",
            "loader": "fabric", "loader_version": "0.15.0",
        })
        called = []

        def fake_export(profile_id, **kwargs):
            called.append((profile_id, kwargs))
            target = self.root / "exports" / "pack.mrpack"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"MRPACK")
            return {
                "path": "exports/pack.mrpack", "abs_path": str(target),
                "size": 6, "filename": "pack.mrpack", "format": "mrpack",
            }

        self.app.archive.export_mrpack = fake_export
        status, data = self.json(
            "POST", f"/api/profiles/{profile['id']}/export",
            {"include_saves": True, "format": "mrpack"},
        )
        self.assertEqual(status, 200)
        task = self.wait_task(data["task"]["id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        self.assertEqual(task["result"]["format"], "mrpack")
        self.assertEqual(called[0][0], profile["id"])
        self.assertTrue(called[0][1]["include_saves"])
        status, raw, _ = self.request("GET", "/api/export/download?file=pack.mrpack")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"MRPACK")

    def test_import_modrinth_version_id_passed_to_resolver(self):
        resolved = []
        downloads = []
        self.fake_pack_download(downloads)
        self.app.profiles.install = lambda pid, task: {"version_id": "1.20.1"}
        found = {
            "url": "https://cdn.modrinth.com/data/P/versions/V/pack.mrpack",
            "filename": "pack.mrpack", "sha1": "c" * 40, "size": 10,
            "title": "Pack", "version": "1.2.3",
        }

        def resolver(reference, version_id=None):
            resolved.append((reference, version_id))
            return dict(found)

        self.app.archive.modrinth_pack_url = resolver
        status, data = self.json("POST", "/api/import/modrinth", {
            "url": "fabulously-optimized", "version_id": "VERSION-ID",
        })
        self.assertEqual(status, 200)
        task = self.wait_task(data["task"]["id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        self.assertEqual(resolved, [("fabulously-optimized", "VERSION-ID")])
        self.assertEqual(downloads[0][1], "c" * 40)

    def wait_task(self, task_id, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            _, data = self.json("GET", f"/api/tasks/{task_id}")
            task = data.get("task") or {}
            if task.get("status") not in ("queued", "running"):
                return task
            time.sleep(0.02)
        self.fail("task did not finish")

    def mrpack_bytes(self):
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("modrinth.index.json", json.dumps({
                "formatVersion": 1,
                "game": "minecraft",
                "name": "Server Pack",
                "summary": "",
                "dependencies": {"minecraft": "1.20.1", "fabric-loader": "0.15.11"},
                "files": [{
                    "path": "mods/sodium.jar",
                    "hashes": {"sha1": "a" * 40},
                    "fileSize": 4,
                    "downloads": [
                        "https://cdn.modrinth.com/data/AANobbMI/versions/V1/sodium.jar"
                    ],
                }],
            }))
            zf.writestr("overrides/config/x.txt", "x")
        return buffer.getvalue()

    def fake_pack_download(self, calls):
        def download(url, dest, sha1=None, size=None, **kwargs):
            calls.append((url, sha1))
            target = Path(dest)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.mrpack_bytes() if target.suffix == ".mrpack" else b"mod")
            return target

        self.app.http.download = download

    def test_import_raw_mrpack(self):
        calls = []
        self.fake_pack_download(calls)
        self.app.profiles.install = lambda pid, task: {"version_id": "1.20.1"}
        status, data = self.raw("POST", "/api/import", self.mrpack_bytes(), {
            "Content-Type": "application/zip",
            "X-Filename": "pack.mrpack",
        })
        self.assertEqual(status, 200)
        # Ответ приходит сразу, работа идёт в задаче.
        self.assertIn("task", data)
        task = self.wait_task(data["task"]["id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        result = task["result"]
        self.assertEqual(result["format"], "mrpack")
        profile_id = result["profile_id"]
        profile = self.app.profiles.get(profile_id)
        self.assertEqual(profile["loader"], "fabric")
        self.assertEqual(profile["mc_version"], "1.20.1")
        directory = self.app.paths.profile_dir(profile_id)
        self.assertTrue((directory / "mods" / "sodium.jar").is_file())
        self.assertTrue((directory / "config" / "x.txt").is_file())

    def test_import_modrinth_link(self):
        calls = []
        self.fake_pack_download(calls)
        self.app.profiles.install = lambda pid, task: {"version_id": "1.20.1"}
        found = {
            "url": "https://cdn.modrinth.com/data/P/versions/V/pack.mrpack",
            "filename": "pack.mrpack",
            "sha1": "b" * 40,
            "size": 10,
            "title": "Fabulously Optimized",
            "version": "1.2.3",
        }
        self.app.archive.modrinth_pack_url = lambda reference: dict(found, reference=reference)
        status, data = self.json("POST", "/api/import/modrinth", {
            "url": "https://modrinth.com/modpack/fabulously-optimized",
        })
        self.assertEqual(status, 200)
        self.assertIn("task", data)
        task = self.wait_task(data["task"]["id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        result = task["result"]
        self.assertEqual(result["format"], "mrpack")
        self.assertEqual(result["pack"]["title"], "Fabulously Optimized")
        self.assertEqual(calls[0][1], "b" * 40)
        self.assertTrue(
            (self.app.paths.profile_dir(result["profile_id"]) / "mods" / "sodium.jar").is_file()
        )

    def test_import_modrinth_link_requires_reference(self):
        status, data = self.json("POST", "/api/import/modrinth", {"url": "  "})
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_import_raw_zip(self):
        profile = self.app.profiles.create({
            "name": "Packed", "mc_version": "1.20.1",
            "loader": "fabric", "loader_version": "0.15.0",
        })
        target = self.app.paths.profile_dir(profile["id"]) / "mods" / "a.jar"
        target.write_bytes(b"mod")
        export = self.app.archive.export(profile["id"])
        payload = (self.root / export["path"]).read_bytes()
        calls = []
        self.app.profiles.install = lambda pid, task: calls.append(pid) or {"version_id": "1.20.1"}
        status, data = self.raw("POST", "/api/import", payload, {
            "Content-Type": "application/zip",
            "X-Filename": "pack.zip",
        })
        self.assertEqual(status, 200)
        task = self.wait_task(data["task"]["id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        result = task["result"]
        self.assertNotEqual(result["profile_id"], profile["id"])
        self.assertTrue(
            (self.app.paths.profile_dir(result["profile_id"]) / "mods" / "a.jar").is_file()
        )

    def test_unknown_api_route(self):
        status, data = self.json("GET", "/api/nope")
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    def test_cross_origin_blocked(self):
        status, data = self.json("POST", "/api/settings/language", {"language": "en"},
                                 headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    def test_task_cancel_unknown(self):
        status, data = self.json("POST", "/api/tasks/nope/cancel", {})
        self.assertEqual(status, 404)

    def test_task_cancel_stops_cooperative_work(self):
        started = threading.Event()

        def work(task):
            started.set()
            for _ in range(400):
                task.check_cancelled()
                time.sleep(0.02)
            return {}

        task = self.app.tasks.submit("test", "Cancel me", work)
        self.assertTrue(started.wait(5))
        status, data = self.json("POST", f"/api/tasks/{task.id}/cancel", {})
        self.assertEqual(status, 200)
        self.assertTrue(data["cancelled"])
        deadline = time.time() + 5
        state = None
        while time.time() < deadline:
            _, data = self.json("GET", f"/api/tasks/{task.id}")
            state = data["task"]["status"]
            if state == "cancelled":
                break
            time.sleep(0.02)
        self.assertEqual(state, "cancelled")

    def test_task_cancel_for_finished_task_is_noop(self):
        task = self.app.tasks.submit("test", "Quick", lambda t: {})
        deadline = time.time() + 5
        while task.status in ("queued", "running") and time.time() < deadline:
            time.sleep(0.02)
        status, data = self.json("POST", f"/api/tasks/{task.id}/cancel", {})
        self.assertEqual(status, 200)
        self.assertFalse(data["cancelled"])

    def test_pack_icon_is_applied_to_imported_profile(self):
        profile = self.app.profiles.create({
            "name": "Pack icon", "mc_version": "1.20.1", "loader": "vanilla",
        })
        _apply_pack_icon(self.app, profile["id"], "https://cdn.example/icon.png")
        self.assertEqual(
            self.app.profiles.get(profile["id"])["icon"],
            "https://cdn.example/icon.png",
        )
        _apply_pack_icon(self.app, profile["id"], "")
        self.assertEqual(
            self.app.profiles.get(profile["id"])["icon"],
            "https://cdn.example/icon.png",
        )

    def test_install_is_not_started_twice(self):
        profile = self.app.profiles.create({
            "name": "Double", "mc_version": "1.20.1", "loader": "vanilla",
        })
        release = threading.Event()
        self.addCleanup(release.set)

        def slow_install(profile_id, task):
            release.wait(5)
            return {"version_id": "1.20.1"}

        self.app.profiles.install = slow_install
        first = self.json("POST", f"/api/profiles/{profile['id']}/install")[1]["task"]
        second = self.json("POST", f"/api/profiles/{profile['id']}/install")[1]["task"]
        self.assertEqual(first["id"], second["id"])
        active = [
            item for item in self.app.tasks.list()
            if item["kind"] == "install" and item["status"] in ("queued", "running")
        ]
        self.assertEqual(len(active), 1)


if __name__ == "__main__":
    unittest.main()
