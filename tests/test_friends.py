import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from launcher.app import App
from launcher.friends import FriendsService


class FriendsTest(unittest.TestCase):
    def setUp(self):
        self.tmp_a = tempfile.TemporaryDirectory()
        self.tmp_b = tempfile.TemporaryDirectory()
        self.app_a = App(Path(self.tmp_a.name))
        self.app_b = App(Path(self.tmp_b.name))
        self.addCleanup(self.tmp_a.cleanup)
        self.addCleanup(self.tmp_b.cleanup)
        self.addCleanup(self.app_a.friends.stop)
        self.addCleanup(self.app_b.friends.stop)

    def start_pair(self):
        self.app_a.friends.configure({
            "enabled": True, "port": 0, "advertise_host": "127.0.0.1", "name": "Alice",
        })
        self.app_b.friends.configure({
            "enabled": True, "port": 0, "advertise_host": "127.0.0.1", "name": "Bob",
        })
        return self.app_a.friends, self.app_b.friends

    def test_friend_code_roundtrip(self):
        service = self.app_a.friends
        service.configure({
            "enabled": False, "port": 8899, "advertise_host": "127.0.0.1", "name": "Alice",
        })
        code = service.friend_code()
        self.assertTrue(code.startswith("MLF1:"))
        parsed = FriendsService.decode_friend_code(code)
        self.assertEqual(parsed["name"], "Alice")
        self.assertEqual(parsed["host"], "127.0.0.1")
        self.assertEqual(parsed["port"], 8899)
        self.assertGreaterEqual(len(parsed["token"]), 16)

    def test_zero_port_binds_a_free_port(self):
        service = self.app_a.friends
        result = service.configure({
            "enabled": True, "port": 0, "advertise_host": "127.0.0.1", "name": "Alice",
        })
        self.assertTrue(result["enabled"])
        self.assertGreater(result["port"], 0)
        self.assertEqual(result["port"], service.port)
        self.assertEqual(result["address"], f"127.0.0.1:{service.port}")

    def test_presence_and_targeted_invite(self):
        alice, bob = self.start_pair()
        self.assertNotEqual(alice.port, bob.port)
        bob.add_friend(alice.friend_code())
        alice.add_friend(bob.friend_code())
        pa = alice.public(force=True)
        pb = bob.public(force=True)
        self.assertTrue(pa["friends"][0]["online"], pa["friends"][0])
        self.assertTrue(pb["friends"][0]["online"], pb["friends"][0])
        self.assertEqual(pa["friends"][0]["name"], "Bob")
        self.assertEqual(pb["friends"][0]["name"], "Alice")

        profile = self.app_a.profiles.create({
            "name": "Pack A", "mc_version": "1.20.1",
            "loader": "forge", "loader_version": "47.2.0",
        })
        invite = alice.make_invite(
            pa["friends"][0]["id"], "127.0.0.1:25565",
            message="join me", profile_id=profile["id"],
        )
        self.assertEqual(invite["profile_name"], "Pack A")
        self.assertTrue(invite["pack_code"].startswith("MLP1:"))
        self.assertIsNone(alice.info("someone-else")["invite"])
        self.assertEqual(alice.info(pa["friends"][0]["id"])["invite"]["server"], "127.0.0.1:25565")

        incoming = bob.public(force=True)["friends"][0]["invite"]
        self.assertEqual(incoming["server"], "127.0.0.1:25565")
        self.assertEqual(incoming["profile_name"], "Pack A")
        bob.dismiss_invite(incoming["id"])
        self.assertIsNone(bob.public(force=True)["friends"][0]["invite"])

    def test_suggests_lan_world_from_logs(self):
        service = self.app_a.friends
        profile = self.app_a.profiles.create({
            "name": "LAN Pack", "mc_version": "1.20.1",
        })
        service.set_server("", profile["id"])
        logs = self.app_a.paths.profile_dir(profile["id"]) / "logs"
        (logs / "launcher-test.log").write_text(
            "[Render thread/INFO]: Local game hosted on port 54321\n", "utf-8"
        )
        service.local_ip = lambda: "127.0.0.1"
        self.assertEqual(service.suggested_server(), "127.0.0.1:54321")
        self.assertEqual(service.public()["suggested_server"], "127.0.0.1:54321")

    def test_http_requires_token(self):
        alice, _ = self.start_pair()
        url = f"http://127.0.0.1:{alice.port}/info"
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(url, timeout=5)
        self.assertEqual(ctx.exception.code, 401)
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {alice.identity['token']}"}
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)

    def test_remove_friend(self):
        alice, bob = self.start_pair()
        bob.add_friend(alice.friend_code())
        alice.add_friend(bob.friend_code())
        bob_id = alice.public(force=True)["friends"][0]["id"]
        alice.remove_friend(bob_id)
        self.assertEqual(alice.public(force=True)["friends"], [])


if __name__ == "__main__":
    unittest.main()
