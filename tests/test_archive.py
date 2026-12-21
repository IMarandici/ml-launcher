import hashlib
import json
import tempfile
import unittest
import urllib.parse
import zipfile
from pathlib import Path

from launcher.app import App
from launcher.archive import ArchiveError, PACK_FORMAT


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.profile = self.app.profiles.create({
            "name": "Test Pack",
            "mc_version": "1.20.1",
            "loader": "fabric",
            "loader_version": "0.15.0",
        })
        directory = self.app.paths.profile_dir(self.profile["id"])
        (directory / "mods" / "sodium.jar").write_bytes(b"mod-bytes")
        (directory / "config" / "sodium.txt").write_text("config", "utf-8")
        (directory / "resourcepacks" / "pack.zip").write_bytes(b"rp")
        (directory / "saves" / "world").mkdir(parents=True)
        (directory / "saves" / "world" / "level.dat").write_bytes(b"level")
        (directory / "options.txt").write_text("fov:0.5\n", "utf-8")
        self.profile["mods"] = [{
            "provider": "modrinth",
            "project_id": "sodium",
            "version_id": "v1",
            "name": "Sodium",
            "file": f"profiles/{self.profile['id']}/mods/sodium.jar",
            "folder": "mods",
            "kind": "mod",
        }]
        self.app.profiles.save(self.profile)

    def test_export_creates_manifest_and_folders(self):
        result = self.app.archive.export(self.profile["id"])
        archive = self.root / result["path"]
        self.assertTrue(archive.is_file())
        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
            self.assertIn("mlauncher/manifest.json", names)
            self.assertIn("mods/sodium.jar", names)
            self.assertIn("config/sodium.txt", names)
            self.assertIn("options.txt", names)
            self.assertFalse(any(name.startswith("saves/") for name in names))
            manifest = json.loads(zf.read("mlauncher/manifest.json"))
        self.assertEqual(manifest["format"], PACK_FORMAT)
        self.assertEqual(manifest["profile"]["mc_version"], "1.20.1")
        self.assertEqual(manifest["profile"]["loader"], "fabric")

    def test_export_includes_saves_on_request(self):
        result = self.app.archive.export(self.profile["id"], include_saves=True)
        with zipfile.ZipFile(self.root / result["path"]) as zf:
            names = zf.namelist()
        self.assertIn("saves/world/level.dat", names)

    def test_export_custom_filename_stays_in_exports(self):
        result = self.app.archive.export(self.profile["id"], filename="../../outside.zip")
        archive = Path(result["abs_path"])
        self.assertEqual(archive.parent, self.app.paths.exports)

    def test_import_creates_new_profile_with_files(self):
        result = self.app.archive.export(self.profile["id"])
        imported = self.app.archive.import_archive(self.root / result["path"])
        profile = imported["profile"]
        self.assertNotEqual(profile["id"], self.profile["id"])
        directory = self.app.paths.profile_dir(profile["id"])
        self.assertTrue((directory / "mods" / "sodium.jar").is_file())
        self.assertTrue((directory / "config" / "sodium.txt").is_file())
        self.assertTrue((directory / "options.txt").is_file())
        restored = self.app.profiles.get(profile["id"])
        self.assertEqual(restored["mc_version"], "1.20.1")
        self.assertEqual(len(restored["mods"]), 1)

    def test_import_rejects_unsafe_archive(self):
        result = self.app.archive.export(self.profile["id"])
        archive = self.root / result["path"]
        with zipfile.ZipFile(archive, "a") as zf:
            zf.writestr("mods/../../evil.txt", "pwned")
        with self.assertRaises(ArchiveError):
            self.app.archive.import_archive(archive)
        self.assertFalse((self.root.parent / "evil.txt").exists())
        # профиль-неудачник удалён
        self.assertEqual(len(self.app.profiles.list()), 1)

    def test_import_rejects_plain_zip(self):
        bad = self.app.paths.temp / "bad.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("hello.txt", "hi")
        with self.assertRaises(ArchiveError):
            self.app.archive.import_archive(bad)

    def test_missing_mods_restore(self):
        directory = self.app.paths.profile_dir(self.profile["id"])
        (directory / "mods" / "sodium.jar").unlink()
        self.assertEqual(len(self.app.archive.missing_mods(self.profile)), 1)

        def fake_install(profile_id, provider, project_id, **kwargs):
            target = self.app.paths.profile_dir(profile_id) / "mods" / "sodium.jar"
            target.write_bytes(b"restored")
            return {"file": "restored"}

        self.app.mods.install = fake_install
        restored = self.app.archive.restore_mods(self.profile["id"])
        self.assertEqual(len(restored), 1)
        self.assertTrue((directory / "mods" / "sodium.jar").is_file())


    # ------------------------------------------------------------ mrpack
    def make_mrpack(self, *, deps=None, files=None, overrides=None, summary="Fast pack"):
        archive = self.root / "pack.mrpack"
        index = {
            "formatVersion": 1,
            "game": "minecraft",
            "versionId": "1.0",
            "name": "Fabulously Optimized",
            "summary": summary,
            "files": files if files is not None else [],
            "dependencies": deps if deps is not None else {
                "minecraft": "1.20.1",
                "fabric-loader": "0.15.11",
            },
        }
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("modrinth.index.json", json.dumps(index))
            for name, payload in (overrides or {}).items():
                zf.writestr(name, payload)
        return archive

    def fake_downloads(self, calls):
        def download(url, dest, sha1=None, size=None, **kwargs):
            calls.append((url, Path(dest).name, sha1, size))
            target = Path(dest)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"downloaded")
            return target

        self.app.http.download = download

    def test_import_mrpack_detects_modrinth_format(self):
        archive = self.make_mrpack()
        self.assertTrue(self.app.archive.is_mrpack(archive))
        self.assertFalse(self.app.archive.is_mrpack(self.root / "nope.zip"))

    def test_import_mrpack_creates_profile_and_files(self):
        files = [
            {
                "path": "mods/sodium.jar",
                "hashes": {"sha1": "a" * 40},
                "fileSize": 10,
                "downloads": [
                    "https://cdn.modrinth.com/data/AANobbMI/versions/SoMeThInG/sodium.jar"
                ],
                "env": {"client": "required"},
            },
            {
                "path": "config/sodium-options.json",
                "hashes": {},
                "fileSize": 1,
                "downloads": ["https://example.com/config.json"],
            },
            {
                "path": "mods/server-only.jar",
                "hashes": {"sha1": "b" * 40},
                "fileSize": 5,
                "downloads": ["https://cdn.modrinth.com/data/XXXX/versions/1/x.jar"],
                "env": {"client": "unsupported"},
            },
        ]
        archive = self.make_mrpack(files=files, overrides={
            "overrides/config/base.txt": "base",
            "client-overrides/config/client.txt": "client",
        })
        calls = []
        self.fake_downloads(calls)
        result = self.app.archive.import_mrpack(archive)
        profile = result["profile"]
        self.assertEqual(result["format"], "mrpack")
        self.assertEqual(profile["mc_version"], "1.20.1")
        self.assertEqual(profile["loader"], "fabric")
        self.assertEqual(profile["loader_version"], "0.15.11")
        self.assertEqual(profile["notes"], "Fast pack")

        directory = self.app.paths.profile_dir(profile["id"])
        self.assertTrue((directory / "mods" / "sodium.jar").is_file())
        self.assertTrue((directory / "config" / "sodium-options.json").is_file())
        self.assertFalse((directory / "mods" / "server-only.jar").exists())
        self.assertEqual((directory / "config" / "base.txt").read_text("utf-8"), "base")
        self.assertEqual((directory / "config" / "client.txt").read_text("utf-8"), "client")
        # overrides/ и client-overrides/ не должны оставаться как папки
        self.assertFalse((directory / "overrides").exists())
        self.assertFalse((directory / "client-overrides").exists())

        saved = self.app.profiles.get(profile["id"])
        self.assertEqual(len(saved["mods"]), 1)
        entry = saved["mods"][0]
        self.assertEqual(entry["provider"], "modrinth")
        self.assertEqual(entry["project_id"], "AANobbMI")
        self.assertEqual(entry["version_id"], "SoMeThInG")
        self.assertEqual(entry["kind"], "mod")
        self.assertEqual(entry["file"], f"profiles/{profile['dir']}/mods/sodium.jar")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][2], "a" * 40)
        self.assertEqual(saved["pack_format"], "mrpack")

    def test_import_mrpack_forge_and_vanilla_loaders(self):
        archive = self.make_mrpack(deps={"minecraft": "1.20.1", "forge": "47.2.0"})
        result = self.app.archive.import_archive(archive)
        profile = result["profile"]
        self.assertEqual(profile["loader"], "forge")
        self.assertEqual(profile["loader_version"], "47.2.0")

        vanilla = self.root / "vanilla.mrpack"
        with zipfile.ZipFile(vanilla, "w") as zf:
            zf.writestr("modrinth.index.json", json.dumps({
                "formatVersion": 1,
                "game": "minecraft",
                "name": "Vanilla Pack",
                "files": [],
                "dependencies": {"minecraft": "1.21.1"},
            }))
        result = self.app.archive.import_archive(vanilla)
        self.assertEqual(result["profile"]["loader"], "vanilla")
        self.assertEqual(result["profile"]["loader_version"], "")

    def test_import_mrpack_rejects_quilt_and_unsafe_paths(self):
        quilt = self.make_mrpack(deps={"minecraft": "1.20.1", "quilt-loader": "0.23.1"})
        with self.assertRaises(ArchiveError):
            self.app.archive.import_mrpack(quilt)

        unsafe = self.make_mrpack(files=[{
            "path": "mods/../../evil.jar",
            "hashes": {},
            "downloads": ["https://cdn.modrinth.com/data/A/versions/1/e.jar"],
        }])
        with self.assertRaises(ArchiveError):
            self.app.archive.import_mrpack(unsafe)
        self.assertFalse((self.root.parent / "evil.jar").exists())
        # Профиль-неудачник удалён: остался только профиль из setUp.
        self.assertEqual(len(self.app.profiles.list()), 1)

    def test_import_mrpack_without_minecraft(self):
        archive = self.make_mrpack(deps={"fabric-loader": "0.15.11"})
        with self.assertRaises(ArchiveError):
            self.app.archive.import_mrpack(archive)

    def test_modrinth_pack_url_resolution(self):
        def fake_get_json(url, **kwargs):
            if url.endswith("/version"):
                return [{
                    "id": "VER1",
                    "version_number": "1.2.3",
                    "files": [
                        {"filename": "pack.mrpack", "primary": True,
                         "url": "https://cdn.modrinth.com/data/P/versions/VER1/pack.mrpack",
                         "hashes": {"sha1": "c" * 40}, "size": 5},
                        {"filename": "extra.zip", "primary": False,
                         "url": "https://example.com/extra.zip"},
                    ],
                }]
            return {"id": "P", "title": "Fabulously Optimized", "project_type": "modpack",
                    "icon_url": "https://cdn.modrinth.com/icon.png"}

        self.app.http.get_json = fake_get_json
        found = self.app.archive.modrinth_pack_url(
            "https://modrinth.com/modpack/fabulously-optimized"
        )
        self.assertEqual(found["filename"], "pack.mrpack")
        self.assertEqual(found["sha1"], "c" * 40)
        self.assertEqual(found["title"], "Fabulously Optimized")
        self.assertEqual(found["version"], "1.2.3")
        self.assertEqual(found["icon"], "https://cdn.modrinth.com/icon.png")

        direct = self.app.archive.modrinth_pack_url("https://cdn.example.net/a/b/pack.mrpack")
        self.assertEqual(direct["url"], "https://cdn.example.net/a/b/pack.mrpack")
        with self.assertRaises(ArchiveError):
            self.app.archive.modrinth_pack_url("https://example.com/not-a-pack")

    def test_modrinth_pack_url_rejects_non_modpack(self):
        self.app.http.get_json = lambda url, **kwargs: {
            "id": "X", "title": "Sodium", "project_type": "mod",
        }
        with self.assertRaises(ArchiveError):
            self.app.archive.modrinth_pack_url("sodium")


class MrpackExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.profile = self.app.profiles.create({
            "name": "Test Pack",
            "mc_version": "1.20.1",
            "loader": "fabric",
            "loader_version": "0.15.0",
        })
        directory = self.app.paths.profile_dir(self.profile["id"])
        sodium = b"sodium-bytes"
        manual = b"manual-mod"
        (directory / "mods").mkdir(parents=True, exist_ok=True)
        (directory / "mods" / "sodium.jar").write_bytes(sodium)
        (directory / "mods" / "manual.jar").write_bytes(manual)
        (directory / "config").mkdir(exist_ok=True)
        (directory / "config" / "sodium.txt").write_text("config", "utf-8")
        (directory / "resourcepacks").mkdir(exist_ok=True)
        (directory / "resourcepacks" / "pack.zip").write_bytes(b"rp")
        (directory / "saves" / "world").mkdir(parents=True)
        (directory / "saves" / "world" / "level.dat").write_bytes(b"level")
        (directory / "options.txt").write_text("fov:0.5\n", "utf-8")
        folder = self.profile.get("dir") or self.profile["id"]
        sha1 = hashlib.sha1(sodium).hexdigest()
        sha512 = hashlib.sha512(sodium).hexdigest()
        self.sha1 = sha1
        self.sha512 = sha512
        self.sodium_url = "https://cdn.modrinth.com/data/sodium/versions/v1/sodium.jar"
        self.app.profiles.save({
            **self.app.profiles.get(self.profile["id"]),
            "mods": [
                {
                    "provider": "modrinth", "project_id": "sodium", "version_id": "v1",
                    "name": "Sodium",
                    "file": f"profiles/{folder}/mods/sodium.jar",
                    "folder": "mods", "kind": "mod", "sha1": sha1,
                },
                {
                    "provider": "curseforge", "project_id": "42", "version_id": "7",
                    "name": "Manual", "file": f"profiles/{folder}/mods/manual.jar",
                    "folder": "mods", "kind": "mod",
                },
            ],
        })
        sodium_url = self.sodium_url
        sodium_bytes = sodium

        class ExportHttp:
            def __init__(self):
                self.urls = []

            @staticmethod
            def get_json(url, headers=None, timeout=None):
                if "/versions?ids=" in url:
                    ids = json.loads(urllib.parse.unquote(url.split("ids=", 1)[1]))
                    if "v1" in ids:
                        return [{
                            "id": "v1", "project_id": "sodium",
                            "files": [{
                                "filename": "sodium.jar", "primary": True,
                                "url": sodium_url, "size": len(sodium_bytes),
                                "hashes": {"sha1": sha1, "sha512": sha512},
                            }],
                        }]
                    return []
                if "/projects?ids=" in url:
                    return [{
                        "id": "sodium", "title": "Sodium",
                        "client_side": "required", "server_side": "unsupported",
                    }]
                raise AssertionError(f"неожиданный URL: {url}")

            def download(self, url, dest, **kwargs):
                self.urls.append(url)
                target = Path(dest)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(sodium_bytes if "sodium" in url else b"x")
                return target

        self.app.http = ExportHttp()

    def test_export_mrpack_index_and_overrides(self):
        result = self.app.archive.export_mrpack(self.profile["id"])
        self.assertEqual(result["format"], "mrpack")
        self.assertTrue(result["filename"].endswith(".mrpack"))
        archive = self.root / result["path"]
        self.assertEqual(archive.parent, self.app.paths.exports)
        with zipfile.ZipFile(archive) as zf:
            names = sorted(zf.namelist())
            index = json.loads(zf.read("modrinth.index.json"))
        self.assertEqual(index["formatVersion"], 1)
        self.assertEqual(index["game"], "minecraft")
        self.assertEqual(index["name"], "Test Pack")
        self.assertTrue(index["versionId"])
        self.assertEqual(index["dependencies"], {
            "minecraft": "1.20.1", "fabric-loader": "0.15.0",
        })
        self.assertEqual(len(index["files"]), 1)
        entry = index["files"][0]
        self.assertEqual(entry["path"], "mods/sodium.jar")
        self.assertEqual(entry["hashes"], {"sha1": self.sha1, "sha512": self.sha512})
        self.assertEqual(entry["downloads"], [self.sodium_url])
        self.assertEqual(entry["env"], {"client": "required", "server": "unsupported"})
        self.assertEqual(entry["fileSize"], len(b"sodium-bytes"))
        self.assertIn("overrides/config/sodium.txt", names)
        self.assertIn("overrides/mods/manual.jar", names)
        self.assertIn("overrides/options.txt", names)
        self.assertIn("overrides/resourcepacks/pack.zip", names)
        self.assertNotIn("overrides/mods/sodium.jar", names)
        self.assertFalse(any(name.startswith("overrides/saves/") for name in names))

    def test_export_mrpack_includes_saves_on_request(self):
        result = self.app.archive.export_mrpack(self.profile["id"], include_saves=True)
        with zipfile.ZipFile(self.root / result["path"]) as zf:
            names = zf.namelist()
        self.assertIn("overrides/saves/world/level.dat", names)

    def test_export_mrpack_custom_filename_stays_in_exports(self):
        result = self.app.archive.export_mrpack(self.profile["id"], filename="../../outside.zip")
        archive = Path(result["abs_path"])
        self.assertEqual(archive.parent, self.app.paths.exports)
        self.assertTrue(archive.name.endswith(".mrpack"))

    def test_export_mrpack_modified_file_goes_to_overrides(self):
        directory = self.app.paths.profile_dir(self.profile["id"])
        (directory / "mods" / "sodium.jar").write_bytes(b"modified")
        result = self.app.archive.export_mrpack(self.profile["id"])
        with zipfile.ZipFile(self.root / result["path"]) as zf:
            index = json.loads(zf.read("modrinth.index.json"))
            names = zf.namelist()
        self.assertEqual(index["files"], [])
        self.assertIn("overrides/mods/sodium.jar", names)

    def test_export_mrpack_imports_back_as_mrpack(self):
        result = self.app.archive.export_mrpack(self.profile["id"])
        imported = self.app.archive.import_mrpack(self.root / result["path"])
        profile = imported["profile"]
        self.assertEqual(imported["format"], "mrpack")
        self.assertEqual(profile["mc_version"], "1.20.1")
        self.assertEqual(profile["loader"], "fabric")
        self.assertEqual(profile["loader_version"], "0.15.0")
        directory = self.app.paths.profile_dir(profile["id"])
        self.assertTrue((directory / "mods" / "sodium.jar").is_file())
        self.assertTrue((directory / "mods" / "manual.jar").is_file())
        self.assertTrue((directory / "config" / "sodium.txt").is_file())


class CurseForgePackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = App(self.root)
        self.addCleanup(self.tmp.cleanup)
        self.app.config.set("curseforge_api_key", "key")

        class FakeCF:
            def __init__(self):
                self.downloads = []

            @staticmethod
            def get_json(url, headers=None, timeout=None):
                assert "/mods/10/files/20" in url, url
                return {"data": {
                    "id": 20,
                    "fileName": "a.jar",
                    "downloadUrl": "https://cdn.example/a.jar",
                    "fileLength": 3,
                    "hashes": [{"algo": 1, "value": "abc"}],
                }}

            def download(self, url, dest, **kwargs):
                self.downloads.append(url)
                dest = Path(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"JAR")
                return dest

        self.app.http = FakeCF()

    def test_import_curseforge_pack(self):
        archive = self.root / "pack.zip"
        manifest = {
            "minecraft": {
                "version": "1.20.1",
                "modLoaders": [{"id": "fabric-0.15.11", "primary": True}],
            },
            "manifestType": "minecraftModpack",
            "manifestVersion": 1,
            "name": "CF Pack",
            "version": "1.0",
            "author": "me",
            "files": [{"projectID": 10, "fileID": 20, "required": True}],
            "overrides": "overrides",
        }
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("manifest.json", json.dumps(manifest))
            zf.writestr("overrides/config/x.txt", "x")

        result = self.app.archive.import_curseforge(archive)
        profile = result["profile"]
        self.assertEqual(result["format"], "curseforge")
        self.assertEqual(profile["mc_version"], "1.20.1")
        self.assertEqual(profile["loader"], "fabric")
        self.assertEqual(profile["loader_version"], "0.15.11")
        directory = self.app.paths.profile_dir(profile["id"])
        self.assertTrue((directory / "mods" / "a.jar").is_file())
        self.assertTrue((directory / "config" / "x.txt").is_file())
        mods = self.app.profiles.get(profile["id"])["mods"]
        self.assertEqual(mods[0]["provider"], "curseforge")
        self.assertEqual(mods[0]["project_id"], "10")

    def test_curseforge_pack_uses_cdn_when_download_url_hidden(self):
        archive = self.root / "pack.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "minecraft": {"version": "1.20.1", "modLoaders": []},
                "files": [{"projectID": 10, "fileID": 20}],
            }))
        self.app.http.get_json = lambda url, **kwargs: {"data": {
            "id": 20, "fileName": "a.jar", "downloadUrl": None,
        }}
        result = self.app.archive.import_curseforge(archive)
        self.assertTrue(result["profile"]["id"])
        self.assertIn(
            "https://mediafilez.forgecdn.net/files/0/20/a.jar",
            self.app.http.downloads,
        )


if __name__ == "__main__":
    unittest.main()
