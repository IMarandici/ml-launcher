import json
import struct
import tempfile
import time
import unittest
from pathlib import Path

from launcher.app import App
from launcher.richpresence import encode_frame
from launcher.server import ApiError, _update_settings

CLIENT_ID = "123456789012345678"


class FakeConnection:
    def __init__(self):
        self.activities = []
        self.alive = True
        self.error = ""
        self.closed = False

    def send_activity(self, activity):
        if not self.alive:
            raise OSError("closed")
        self.activities.append(activity)

    def poll(self):
        return None

    def close(self):
        self.closed = True
        self.alive = False


def wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class FrameTest(unittest.TestCase):
    def test_frame_header_and_json(self):
        frame = encode_frame(1, {"cmd": "SET_ACTIVITY", "value": "тест"})
        op, length = struct.unpack("<II", frame[:8])
        self.assertEqual(op, 1)
        self.assertEqual(length, len(frame) - 8)
        payload = json.loads(frame[8:].decode("utf-8"))
        self.assertEqual(payload["cmd"], "SET_ACTIVITY")
        self.assertEqual(payload["value"], "тест")


class RichPresenceServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.app.richpresence.stop)

    def test_idle_and_playing_text(self):
        self.app.config.patch_section("discord", {"enabled": False, "client_id": ""})
        self.app.richpresence.refresh_config()
        self.app.richpresence.idle()
        activity = self.app.richpresence.status()["activity"]
        self.assertEqual(activity["details"], "В лаунчере")
        self.assertEqual(activity["state"], "Главное меню")

        self.app.richpresence.playing({
            "name": "Lost Souls",
            "mc_version": "1.20.1",
            "loader": "forge",
            "loader_version": "47.4.0",
        })
        activity = self.app.richpresence.status()["activity"]
        self.assertEqual(activity["details"], "Lost Souls")
        self.assertEqual(activity["state"], "Minecraft 1.20.1 · Forge 47.4.0")

    def test_language_switch_updates_idle_text(self):
        self.app.config.patch_section("discord", {"enabled": False, "client_id": ""})
        self.app.set_language("en")
        self.app.richpresence.refresh_config()
        self.app.richpresence.idle()
        activity = self.app.richpresence.status()["activity"]
        self.assertEqual(activity["details"], "In launcher")
        self.assertEqual(activity["state"], "Main menu")

    def test_connects_and_sends_activity_updates(self):
        fake = FakeConnection()
        self.app.richpresence._connect = lambda: fake
        self.app.config.patch_section(
            "discord", {"enabled": True, "client_id": CLIENT_ID}
        )
        self.app.richpresence.refresh_config()
        self.assertTrue(wait_until(lambda: len(fake.activities) >= 1))
        self.assertEqual(fake.activities[0]["details"], "В лаунчере")
        self.assertEqual(fake.activities[0]["state"], "Главное меню")

        self.app.richpresence.playing({
            "name": "Pack",
            "mc_version": "1.20.1",
            "loader": "fabric",
            "loader_version": "0.15.7",
        })
        self.assertTrue(wait_until(lambda: len(fake.activities) >= 2))
        self.assertEqual(fake.activities[-1]["details"], "Pack")
        self.assertEqual(
            fake.activities[-1]["state"], "Minecraft 1.20.1 · Fabric 0.15.7"
        )
        self.assertTrue(self.app.richpresence.status()["connected"])

        self.app.richpresence.stop()
        self.assertTrue(fake.closed)
        self.assertFalse(self.app.richpresence.status()["connected"])

    def test_large_image_is_included(self):
        self.app.config.patch_section(
            "discord",
            {"enabled": False, "client_id": "", "large_image": "ml_launcher"},
        )
        self.app.richpresence.refresh_config()
        self.app.richpresence.idle()
        assets = self.app.richpresence.status()["activity"]["assets"]
        self.assertEqual(assets["large_image"], "ml_launcher")

    def test_profile_icon_wins_over_configured_image(self):
        icon = "https://cdn.modrinth.com/data/AANobbMI/icon.png"
        self.app.config.patch_section(
            "discord",
            {"enabled": False, "client_id": "", "large_image": "ml_launcher"},
        )
        self.app.richpresence.refresh_config()
        self.app.richpresence.playing({
            "name": "Pack",
            "mc_version": "1.20.1",
            "loader": "fabric",
            "loader_version": "0.15.7",
            "icon": icon,
        })
        assets = self.app.richpresence.status()["activity"]["assets"]
        self.assertEqual(assets["large_image"], icon)
        self.assertEqual(assets["large_text"], "Pack")

    def test_non_url_profile_icon_falls_back(self):
        self.app.config.patch_section(
            "discord",
            {"enabled": False, "client_id": "", "large_image": "ml_launcher"},
        )
        self.app.richpresence.refresh_config()
        self.app.richpresence.playing({
            "name": "Pack",
            "mc_version": "1.20.1",
            "loader": "fabric",
            "loader_version": "0.15.7",
            "icon": "🌿",
        })
        assets = self.app.richpresence.status()["activity"]["assets"]
        self.assertEqual(assets["large_image"], "ml_launcher")

    def test_bootstrap_reports_status(self):
        status = self.app.bootstrap()["rich_presence"]
        self.assertIn("enabled", status)
        self.assertIn("configured", status)

    def test_invalid_client_id_is_reported(self):
        self.app.config.patch_section("discord", {"enabled": True, "client_id": "bad"})
        self.app.richpresence.refresh_config()
        status = self.app.richpresence.status()
        self.assertIn("цифр", status["error"])
        self.assertFalse(status["configured"])


class DiscordSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.app.richpresence.stop)

    def test_settings_are_saved(self):
        _update_settings(self.app, {
            "discord": {
                "enabled": True,
                "client_id": CLIENT_ID,
                "large_image": "ml_launcher",
            }
        })
        discord = self.app.config.get("discord")
        self.assertTrue(discord["enabled"])
        self.assertEqual(discord["client_id"], CLIENT_ID)
        self.assertEqual(discord["large_image"], "ml_launcher")

    def test_invalid_client_id_is_rejected(self):
        with self.assertRaises(ApiError):
            _update_settings(self.app, {"discord": {"client_id": "not-a-snowflake"}})

    def test_invalid_asset_key_is_rejected(self):
        with self.assertRaises(ApiError):
            _update_settings(self.app, {"discord": {"large_image": "bad key!"}})

    def test_disabled_status(self):
        _update_settings(self.app, {"discord": {"enabled": False}})
        status = self.app.richpresence.status()
        self.assertFalse(status["enabled"])


if __name__ == "__main__":
    unittest.main()
