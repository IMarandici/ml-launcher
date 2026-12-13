import tempfile
import time
import unittest
from pathlib import Path

from launcher.app import App
from launcher.packcode import PackCodeError, decode_pack


class PackCodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.profile = self.app.profiles.create({
            "name": "Pack",
            "mc_version": "1.20.1",
            "loader": "forge",
            "loader_version": "47.2.0",
        })
        profile = self.app.profiles.get(self.profile["id"])
        profile["mods"] = [
            {
                "provider": "modrinth", "project_id": "sodium", "version_id": "v1",
                "kind": "mod", "file": "mods/sodium.jar", "filename": "sodium.jar",
            },
            {
                "provider": "curseforge", "project_id": "238222", "version_id": "9882487",
                "kind": "mod", "file": "mods/jei.jar", "filename": "jei.jar",
            },
            {
                "provider": "curseforge", "project_id": "453763", "version_id": "9394023",
                "kind": "resourcepack", "file": "resourcepacks/fa.zip", "filename": "fa.zip",
            },
            {
                "provider": "", "project_id": "", "kind": "mod",
                "file": "mods/local.jar", "filename": "local.jar",
            },
        ]
        self.app.profiles.save(profile)

    def test_code_roundtrip_and_skips_local_files(self):
        built = self.app.packcode.build(self.profile["id"])
        self.assertTrue(built["code"].startswith("MLP1:"))
        self.assertEqual(built["manifest"]["mods"], 3)
        self.assertEqual(built["skipped"], ["local.jar"])
        decoded = decode_pack(built["code"])
        self.assertEqual(decoded["name"], "Pack")
        self.assertEqual(decoded["mc"], "1.20.1")
        self.assertEqual(decoded["loader"], "forge")
        self.assertEqual(len(decoded["mods"]), 3)
        self.assertEqual(decoded["mods"][1]["version_id"], "9882487")
        preview = self.app.packcode.preview(built["code"])
        self.assertEqual(len(preview["mods"]), 3)
        self.assertEqual(preview["mods"][0]["filename"], "sodium.jar")

    def test_install_creates_profile_and_installs_exact_versions(self):
        built = self.app.packcode.build(self.profile["id"])
        calls = []
        self.app.profiles.install = lambda pid, task: calls.append(("install", pid)) or {}
        self.app.mods.install = lambda pid, provider, project, **kwargs: calls.append(
            ("mod", provider, project, kwargs.get("version_id"), kwargs.get("kind"))
        ) or {"file": "x"}
        task = self.app.tasks.submit(
            "pack-code", "test",
            lambda item: self.app.packcode.install(built["code"], item, name="Friend Pack"),
        )
        for _ in range(200):
            data = task.to_dict()
            if data["status"] not in ("running", "queued"):
                break
            time.sleep(0.02)
        self.assertEqual(data["status"], "done", data.get("error"))
        result = data["result"]
        self.assertEqual(result["profile_name"], "Friend Pack")
        self.assertEqual(result["installed"], 3)
        self.assertEqual(
            calls,
            [
                ("install", result["profile_id"]),
                ("mod", "modrinth", "sodium", "v1", "mod"),
                ("mod", "curseforge", "238222", "9882487", "mod"),
                ("mod", "curseforge", "453763", "9394023", "resourcepack"),
            ],
        )

    def test_failed_install_removes_partial_profile(self):
        built = self.app.packcode.build(self.profile["id"])
        self.app.profiles.install = lambda pid, task: (_ for _ in ()).throw(RuntimeError("boom"))
        task = self.app.tasks.submit(
            "pack-code", "test",
            lambda item: self.app.packcode.install(built["code"], item, name="Broken Pack"),
        )
        for _ in range(200):
            data = task.to_dict()
            if data["status"] not in ("running", "queued"):
                break
            time.sleep(0.02)
        self.assertEqual(data["status"], "error")
        self.assertNotIn("Broken Pack", [p["name"] for p in self.app.profiles.list()])

    def test_invalid_code(self):
        with self.assertRaises(PackCodeError):
            decode_pack("nope")
        with self.assertRaises(PackCodeError):
            decode_pack("MLP1:")


if __name__ == "__main__":
    unittest.main()
