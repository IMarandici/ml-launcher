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
        self.assets = [
            {"name": "e4steam-forge-mc1.18.2-1.20.2-v0.3.8.jar",
             "browser_download_url": "https://example/e4steam-forge.jar", "size": 3},
            {"name": "e4steam-fabric-quilt-mc1.19-1.21.11-v0.3.8.jar",
             "browser_download_url": "https://example/e4steam-fabric.jar", "size": 3},
            {"name": "e4steam-fabric-mc26.4-v0.3.9-26.4.1.jar",
             "browser_download_url": "https://example/e4steam-264.jar", "size": 3},
            {"name": "e4steam-neoforge-mc1.20.2-26.3-v0.3.8.jar",
             "browser_download_url": "https://example/e4steam-neoforge.jar", "size": 3},
        ]
        self.app.steam._e4steam_release = lambda: (self.assets, "v0.3.9")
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

    def make_profile(self, loader="forge", mc="1.20.1"):
        return self.app.profiles.create({
            "name": f"Steam {loader}",
            "mc_version": mc,
            "loader": loader,
            "loader_version": "" if loader == "vanilla" else "1.0",
        })

    def test_compatibility_matrix(self):
        compat = self.app.steam.compatibility_for
        self.assertTrue(compat("1.20.1", "forge")["available"])
        self.assertFalse(compat("26.4", "forge")["available"])
        self.assertTrue(compat("26.4", "fabric")["available"])
        self.assertTrue(compat("26.3", "neoforge")["available"])
        self.assertFalse(compat("26.4", "neoforge")["available"])
        self.assertFalse(compat("1.20.1", "vanilla")["available"])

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

    def test_prepare_rejects_incompatible_version_before_install(self):
        profile = self.make_profile("forge", mc="26.4")
        with self.assertRaises(SteamError):
            self.app.steam.prepare(profile["id"], FakeTask())
        self.assertEqual(self.calls, [])
        status = self.app.steam.profile_status(profile["id"])
        self.assertFalse(status["e4steam_compatible"])
        self.assertFalse(status["ready"])

    def test_direct_github_fallback(self):
        profile = self.make_profile("forge")
        self.app.config.set("curseforge_api_key", "")

        def fail_install(*args, **kwargs):
            raise RuntimeError("providers unavailable")

        def fake_download(url, dest, **kwargs):
            dest = Path(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"JAR")
            return dest

        self.app.mods.install = fail_install
        self.app.http.download = fake_download
        result = self.app.steam.prepare(profile["id"], FakeTask())
        self.assertTrue(result["e4steam"])
        entries = self.app.profiles.get(profile["id"])["mods"]
        self.assertEqual(entries[0]["provider"], "github")
        self.assertIn("e4steam", entries[0]["filename"])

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
