import base64
import json
import tempfile
import time
import unittest
from pathlib import Path

from launcher.accounts import AuthError, guest_account
from launcher.app import App
from launcher.util import offline_uuid


def png_texture(width: int, height: int) -> bytes:
    """Минимальный PNG с корректным IHDR — достаточно для проверки текстур."""
    header = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )
    return header + b"x" * 200


class OfflineAccountTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)

    def test_offline_uuid_is_stable_v3(self):
        first = offline_uuid("Steve")
        self.assertEqual(first, offline_uuid("Steve"))
        self.assertNotEqual(first, offline_uuid("Alex"))
        self.assertEqual(first.split("-")[2][0], "3")

    def test_add_and_select_offline(self):
        account = self.app.accounts.add_offline("Steve")
        self.assertEqual(account["type"], "offline")
        self.assertEqual(account["username"], "Steve")
        self.assertEqual(account["uuid"], offline_uuid("Steve"))
        self.assertEqual(self.app.accounts.active_account()["id"], account["id"])
        # повторное добавление не плодит дубликаты
        again = self.app.accounts.add_offline("Steve")
        self.assertEqual(again["id"], account["id"])
        self.assertEqual(len(self.app.config.accounts), 1)

    def test_invalid_nickname_rejected(self):
        for bad in ("", "ab", "a" * 17, "bad nick", "ник", "a;b"):
            with self.assertRaises(ValueError):
                self.app.accounts.add_offline(bad)

    def test_remove_account(self):
        account = self.app.accounts.add_offline("Steve")
        self.app.accounts.remove(account["id"])
        self.assertEqual(self.app.config.accounts, [])
        self.assertIsNone(self.app.config.get("selected_account"))

    def test_guest_fallback(self):
        account = self.app.accounts.active_account()
        self.assertEqual(account["username"], "Player")
        self.assertEqual(account["type"], "offline")
        self.assertEqual(account["uuid"], offline_uuid("Player"))
        self.assertEqual(guest_account()["uuid"], account["uuid"])

    def test_public_list_marks_selected(self):
        account = self.app.accounts.add_offline("Steve")
        listing = self.app.accounts.list_public()
        selected = [item for item in listing if item["selected"]]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["id"], account["id"])

    def test_avatar_is_cached_inside_root(self):
        account = self.app.accounts.add_offline("Steve")
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 200
        calls = []

        def request(method, url, **kwargs):
            calls.append((method, url, kwargs.get("retries")))
            if "mc-heads.net/avatar/" in url:
                return png
            raise RuntimeError("unexpected url")

        self.app.http.request = request
        self.assertEqual(self.app.accounts.avatar(account), png)
        self.assertEqual(len(calls), 1)
        cache = self.app.paths.avatars / (account["uuid"].replace("-", "") + ".png")
        self.assertTrue(cache.is_file())
        self.assertEqual(cache.read_bytes(), png)
        self.assertTrue(str(cache).startswith(str(self.app.paths.root)))

        calls.clear()
        self.assertEqual(self.app.accounts.avatar(account), png)
        self.assertEqual(calls, [], "повторный запрос должен брать кэш")

    def test_avatar_falls_back_when_unavailable(self):
        account = self.app.accounts.add_offline("Alex")

        def fail(*args, **kwargs):
            raise RuntimeError("no network")

        self.app.http.request = fail
        self.assertIsNone(self.app.accounts.avatar(account))
        self.assertEqual(list(self.app.paths.avatars.glob("*.png")), [])

    def test_skin_and_cape_are_cached_inside_root(self):
        account = self.app.accounts.add_offline("Steve")
        skin = png_texture(64, 64)
        cape = png_texture(64, 32)
        calls = []

        def request(method, url, **kwargs):
            calls.append(url)
            if "mc-heads.net/skin/" in url:
                return skin
            if "mc-heads.net/cape/" in url:
                return cape
            raise RuntimeError("unexpected url")

        self.app.http.request = request
        self.assertEqual(self.app.accounts.skin(account), skin)
        self.assertEqual(self.app.accounts.cape(account), cape)
        key = account["uuid"].replace("-", "")
        skin_cache = self.app.paths.skins / f"{key}.png"
        cape_cache = self.app.paths.capes / f"{key}.png"
        self.assertEqual(skin_cache.read_bytes(), skin)
        self.assertEqual(cape_cache.read_bytes(), cape)
        self.assertTrue(str(skin_cache).startswith(str(self.app.paths.root)))

        calls.clear()
        self.assertEqual(self.app.accounts.skin(account), skin)
        self.assertEqual(self.app.accounts.cape(account), cape)
        self.assertEqual(calls, [], "повторный запрос должен брать кэш")

    def test_msa_cape_uses_mojang_textures(self):
        account = {
            "id": "msa-test",
            "type": "msa",
            "username": "IMarandici",
            "uuid": "fb7d497f-18f9-42ef-ae9f-b74fc60b0793",
        }
        cape = png_texture(64, 32)
        texture_url = "https://textures.minecraft.net/texture/abc"
        value = base64.b64encode(
            json.dumps({"textures": {"CAPE": {"url": texture_url}}}).encode()
        ).decode()
        calls = []

        def get_json(url, **kwargs):
            self.assertIn("sessionserver.mojang.com", url)
            return {"properties": [{"name": "textures", "value": value}]}

        def request(method, url, **kwargs):
            calls.append(url)
            if url == texture_url:
                return cape
            raise RuntimeError("unexpected url")

        self.app.http.get_json = get_json
        self.app.http.request = request
        self.assertEqual(self.app.accounts.cape(account), cape)
        self.assertEqual(calls[0], texture_url)
        self.assertFalse((self.app.paths.capes / "fb7d497f18f942efae9fb74fc60b0793.v2.none").exists())

    def test_invalid_skin_texture_rejected(self):
        account = self.app.accounts.add_offline("Alex")
        self.app.http.request = lambda *args, **kwargs: png_texture(32, 32)
        self.assertIsNone(self.app.accounts.skin(account))
        self.assertEqual(list(self.app.paths.skins.glob("*.png")), [])

    def test_missing_cape_is_negative_cached(self):
        account = self.app.accounts.add_offline("Alex")
        calls = []

        def fail(method, url, **kwargs):
            calls.append(url)
            raise RuntimeError("no network")

        self.app.http.request = fail
        self.assertIsNone(self.app.accounts.cape(account))
        marker = self.app.paths.capes / (account["uuid"].replace("-", "") + ".v2.none")
        self.assertTrue(marker.is_file())

        calls.clear()
        self.assertIsNone(self.app.accounts.cape(account))
        self.assertEqual(calls, [], "недавняя неудача не должна повторять запросы")


class MicrosoftFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.profile_id = "0123456789abcdef0123456789abcdef"
        self.calls = []

        def post_json(url, payload, headers=None, timeout=None):
            self.calls.append((url, payload))
            if "user.auth.xboxlive.com" in url:
                return {"Token": "xbl-token", "DisplayClaims": {"xui": [{"uhs": "uhs-1"}]}}
            if "xsts.auth.xboxlive.com" in url:
                return {
                    "Token": "xsts-token",
                    "DisplayClaims": {"xui": [{"uhs": "uhs-1", "xid": "2535400000000000"}]},
                }
            if "login_with_xbox" in url:
                self.assertIn("XBL3.0 x=uhs-1;xsts-token", payload["identityToken"])
                return {"access_token": "mc-token", "expires_in": 86400}
            raise AssertionError(f"неожиданный URL: {url}")

        def get_json(url, headers=None, timeout=None):
            self.calls.append((url, headers))
            if "minecraft/profile" in url:
                self.assertEqual(headers["Authorization"], "Bearer mc-token")
                return {"id": self.profile_id, "name": "Steve"}
            raise AssertionError(f"неожиданный URL: {url}")

        self.app.http.post_json = post_json
        self.app.http.get_json = get_json

    def test_complete_login_saves_account(self):
        account = self.app.accounts.complete_login({
            "access_token": "ms-access",
            "refresh_token": "ms-refresh",
        })
        self.assertEqual(account["type"], "msa")
        self.assertEqual(account["username"], "Steve")
        self.assertEqual(account["uuid"], "01234567-89ab-cdef-0123-456789abcdef")
        self.assertEqual(account["access_token"], "mc-token")
        self.assertEqual(account["xuid"], "2535400000000000")
        self.assertEqual(len(self.app.config.accounts), 1)
        self.assertEqual(self.app.accounts.active_account()["id"], account["id"])

    def test_expired_account_is_refreshed(self):
        account = {
            "id": "msa-old", "type": "msa", "username": "Old",
            "uuid": "u", "access_token": "old", "refresh_token": "refresh",
            "expires_at": int(time.time()) - 10,
        }
        self.app.config.save_accounts([account])

        def refresh(token):
            self.assertEqual(token, "refresh")
            return {"access_token": "new-ms", "refresh_token": "refresh-2"}

        self.app.accounts.refresh_token = refresh
        fresh = self.app.accounts.refresh_if_needed(self.app.config.accounts[0])
        self.assertEqual(fresh["username"], "Steve")
        self.assertEqual(fresh["refresh_token"], "refresh-2")

    def test_expired_without_refresh_token_raises(self):
        account = {
            "id": "msa-old", "type": "msa", "username": "Old",
            "uuid": "u", "access_token": "old", "expires_at": int(time.time()) - 10,
        }
        with self.assertRaises(AuthError):
            self.app.accounts.refresh_if_needed(account)

    def test_valid_token_is_not_refreshed(self):
        account = {
            "id": "msa", "type": "msa", "username": "Steve", "uuid": "u",
            "access_token": "mc", "expires_at": int(time.time()) + 3600,
        }
        self.assertIs(self.app.accounts.refresh_if_needed(account), account)


class MsaSkinCapeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.account = {
            "id": "msa-test", "type": "msa", "username": "Steve",
            "uuid": "fb7d497f18f942efae9fb74fc60b0793",
            "access_token": "mc-token", "expires_at": int(time.time()) + 3600,
        }

    def test_set_skin_uploads_and_caches(self):
        skin = png_texture(64, 64)
        calls = {}

        def post_multipart(url, fields, files, **kwargs):
            calls["url"] = url
            calls["fields"] = fields
            calls["files"] = files
            calls["headers"] = kwargs.get("headers")
            return {}

        self.app.http.post_multipart = post_multipart
        result = self.app.accounts.set_skin(self.account, skin, "slim")
        self.assertEqual(result["variant"], "slim")
        self.assertEqual(calls["fields"], {"variant": "slim"})
        self.assertEqual(calls["files"]["file"][1], skin)
        self.assertEqual(calls["headers"]["Authorization"], "Bearer mc-token")
        cache = self.app.paths.skins / "fb7d497f18f942efae9fb74fc60b0793.png"
        self.assertEqual(cache.read_bytes(), skin)

    def test_set_skin_rejects_bad_png(self):
        with self.assertRaises(ValueError):
            self.app.accounts.set_skin(self.account, b"not a png")

    def test_offline_account_cannot_change_skin(self):
        account = {"id": "offline", "type": "offline", "username": "Steve", "uuid": "u"}
        with self.assertRaises(AuthError):
            self.app.accounts.set_skin(account, png_texture(64, 64))

    def test_capes_list(self):
        cape_url = "http://textures.minecraft.net/texture/cape"

        def get_json(url, **kwargs):
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer mc-token")
            return {"capes": [{
                "id": "cape-1", "alias": "Migrator", "url": cape_url,
                "state": "ACTIVE",
            }]}

        self.app.http.get_json = get_json
        capes = self.app.accounts.capes(self.account)
        self.assertEqual(capes[0]["alias"], "Migrator")
        self.assertTrue(capes[0]["active"])
        self.assertTrue(capes[0]["url"].startswith("https://"))

    def test_set_cape_and_clear(self):
        cape = png_texture(64, 32)
        calls = []

        def request(method, url, **kwargs):
            calls.append((method, url))
            if method == "GET":
                return cape
            return b"{}"

        def get_json(url, **kwargs):
            return {"capes": [{
                "id": "cape-1", "alias": "Migrator",
                "url": "https://textures.minecraft.net/texture/cape",
                "state": "ACTIVE",
            }]}

        self.app.http.request = request
        self.app.http.get_json = get_json
        self.app.accounts.set_cape(self.account, "cape-1")
        self.assertIn(("PUT", "https://api.minecraftservices.com/minecraft/profile/capes/active"), calls)
        cache = self.app.paths.capes / "fb7d497f18f942efae9fb74fc60b0793.png"
        self.assertEqual(cache.read_bytes(), cape)

        calls.clear()
        self.app.accounts.set_cape(self.account, None)
        self.assertIn(("DELETE", "https://api.minecraftservices.com/minecraft/profile/capes/active"), calls)


if __name__ == "__main__":
    unittest.main()
