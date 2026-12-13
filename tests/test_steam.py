import tempfile
import unittest
from pathlib import Path

from launcher.app import App
from launcher.steam import SteamError


class FakeTask:
    def progress(self, percent=None, *, stage=None, detail=None):
        return None

    def log(self, message):
        return None

    def check_cancelled(self):
        return None


class SteamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.calls = []

        def fake_install(profile_id, provider, project, **kwargs):
            self.calls.append((provider, project, kwargs.get("version_id")))
            profile = self.app.profiles.get(profile_id)
            profile.setdefault("mods", []).append({
                "provider": provider,
                "project_id": project,
                "filename": f"{project}.jar",
                "file": f"mods/{project}.jar",
                "kind": "mod",
            })
            self.app.profiles.save(profile)
            return {"name": project, "file": f"mods/{project}.jar"}

        self.app.mods.install = fake_install

    def make_profile(self, loader="forge"):
        return self.app.profiles.create({
            "name": f"Steam {loader}",
            "mc_version": "1.20.1",
            "loader": loader,
            "loader_version": "" if loader == "vanilla" else "1.0",
        })

    def test_status_reports_steam(self):
        self.app.steam._is_running = lambda: True
        self.app.steam._steam_path = lambda: Path(r"C:\Steam\steam.exe")
        status = self.app.steam.status()
        self.assertTrue(status["running"])
        self.assertIn("steam.exe", status["path"])
        self.assertIn("supported", status)

    def test_prepare_forge_installs_e4steam_only(self):
        profile = self.make_profile("forge")
        result = self.app.steam.prepare(profile["id"], FakeTask())
        self.assertEqual(self.calls, [("modrinth", "e4steam", None)])
        self.assertTrue(result["e4steam"])
        self.assertTrue(result["ready"])
        self.assertFalse(result["fabric_api"])

    def test_prepare_fabric_installs_fabric_api(self):
        profile = self.make_profile("fabric")
        result = self.app.steam.prepare(profile["id"], FakeTask())
        self.assertEqual(
            self.calls,
            [("modrinth", "e4steam", None), ("modrinth", "fabric-api", None)],
        )
        self.assertTrue(result["e4steam"])
        self.assertTrue(result["fabric_api"])
        self.assertTrue(result["ready"])

    def test_prepare_skips_already_installed(self):
        profile = self.make_profile("forge")
        data = self.app.profiles.get(profile["id"])
        data["mods"] = [
            {"provider": "modrinth", "project_id": "e4steam", "filename": "e4steam.jar"},
        ]
        self.app.profiles.save(data)
        result = self.app.steam.prepare(profile["id"], FakeTask())
        self.assertEqual(self.calls, [])
        self.assertTrue(result["ready"])

    def test_prepare_rejects_vanilla(self):
        profile = self.make_profile("vanilla")
        with self.assertRaises(SteamError):
            self.app.steam.prepare(profile["id"], FakeTask())

    def test_falls_back_to_curseforge(self):
        profile = self.make_profile("forge")
        original = self.app.mods.install
        attempts = []

        def fake_install(profile_id, provider, project, **kwargs):
            attempts.append(provider)
            if provider == "modrinth":
                raise RuntimeError("modrinth unavailable")
            return original(profile_id, provider, project, **kwargs)

        self.app.config.set("curseforge_api_key", "key")
        self.app.mods.install = fake_install
        result = self.app.steam.prepare(profile["id"], FakeTask())
        self.assertEqual(attempts, ["modrinth", "curseforge"])
        self.assertTrue(result["e4steam"])

    def test_profile_status_flags(self):
        profile = self.make_profile("fabric")
        status = self.app.steam.profile_status(profile["id"])
        self.assertFalse(status["e4steam"])
        self.assertFalse(status["ready"])
        self.assertFalse(status["profile_ready"])
        self.assertTrue(status["requires_fabric_api"])
        data = self.app.profiles.get(profile["id"])
        data["mods"] = [
            {"provider": "modrinth", "project_id": "e4steam", "filename": "e4steam.jar"},
            {"provider": "modrinth", "project_id": "fabric-api", "filename": "fabric-api.jar"},
        ]
        self.app.profiles.save(data)
        status = self.app.steam.profile_status(profile["id"])
        self.assertTrue(status["e4steam"])
        self.assertTrue(status["fabric_api"])
        self.assertTrue(status["ready"])


if __name__ == "__main__":
    unittest.main()
