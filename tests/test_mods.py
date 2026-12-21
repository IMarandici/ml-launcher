import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from launcher.app import App
from launcher.mods import ModError, curseforge_file_url


class FakeHttp:
    def __init__(self):
        self.downloads = []
        self.json_calls = []
        self.versions = {
            "sodium": [
                {
                    "id": "v-old",
                    "name": "Sodium old",
                    "game_versions": ["1.19.2"],
                    "loaders": ["fabric"],
                    "files": [{
                        "primary": True, "filename": "sodium-old.jar", "url": "https://cdn/old.jar",
                        "size": 3, "hashes": {"sha1": "oldsha"},
                    }],
                    "dependencies": [],
                },
                {
                    "id": "v1",
                    "name": "Sodium 1.0",
                    "game_versions": ["1.20.1"],
                    "loaders": ["fabric"],
                    "files": [{
                        "primary": True, "filename": "sodium.jar", "url": "https://cdn/sodium.jar",
                        "size": 3, "hashes": {"sha1": "sha1"},
                    }],
                    "dependencies": [
                        {"project_id": "dep", "version_id": "d1", "dependency_type": "required"},
                        {"project_id": "opt", "version_id": None, "dependency_type": "optional"},
                    ],
                },
            ],
            "dep": [
                {
                    "id": "d1",
                    "name": "Dependency",
                    "game_versions": ["1.20.1"],
                    "loaders": ["fabric"],
                    "files": [{
                        "primary": True, "filename": "dep.jar", "url": "https://cdn/dep.jar",
                        "size": 3, "hashes": {"sha1": "depsha"},
                    }],
                    "dependencies": [],
                }
            ],
        }

    def get_json(self, url, headers=None, timeout=None):
        self.json_calls.append((url, headers))
        if "/mods/search?" in url:
            return {
                "data": [{
                    "id": 123, "slug": "jei", "name": "JEI", "summary": "Recipe viewer",
                    "logo": {"thumbnailUrl": "https://cdn/jei.png"}, "downloadCount": 500,
                    "authors": [{"name": "mezz"}], "categories": [{"name": "Utility"}],
                    "latestFilesIndexes": [], "links": {"websiteUrl": "https://example"},
                }],
                "pagination": {"totalCount": 1},
            }
        if "/search?" in url:
            return {
                "hits": [{
                    "project_id": "sodium", "slug": "sodium", "title": "Sodium",
                    "description": "Fast renderer", "icon_url": "https://cdn/icon.png",
                    "downloads": 1000, "author": "jellysquid", "categories": ["optimization"],
                    "versions": ["1.20.1"],
                }],
                "total_hits": 1,
            }
        if "/mods/123/files?" in url:
            return {
                "data": [{
                    "id": 7, "displayName": "JEI 1.20.1", "fileName": "jei.jar",
                    "downloadUrl": "https://cdn/jei.jar", "fileLength": 3,
                    "hashes": [{"algo": 1, "value": "cfsha"}],
                    "dependencies": [],
                }]
            }
        if "/project/" in url and url.endswith("/version"):
            project = url.split("/project/")[1].split("/")[0]
            return self.versions[project]
        raise AssertionError(f"неожиданный URL: {url}")

    def post_json(self, url, payload, headers=None, timeout=None):
        self.json_calls.append((url, headers))
        if url.endswith("/version_files/update"):
            return {
                sha: {
                    "id": "v-new",
                    "name": "Sodium new",
                    "files": [{
                        "primary": True,
                        "filename": "sodium-new.jar",
                        "hashes": {"sha1": "newsha"},
                    }],
                }
                for sha in payload.get("hashes") or []
            }
        raise AssertionError(f"неожиданный POST URL: {url}")

    def download(self, url, dest, **kwargs):
        self.downloads.append(url)
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"JAR" + url.encode())
        return dest


class ModrinthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.app.http = FakeHttp()
        self.profile = self.app.profiles.create({
            "name": "Fabric pack", "mc_version": "1.20.1",
            "loader": "fabric", "loader_version": "0.15.0",
        })

    def test_search_mapping(self):
        result = self.app.mods.search("modrinth", "sodium", mc="1.20.1", loader="fabric")
        self.assertEqual(result["total"], 1)
        hit = result["hits"][0]
        self.assertEqual(hit["provider"], "modrinth")
        self.assertEqual(hit["name"], "Sodium")
        url, headers = self.app.http.json_calls[0]
        self.assertIn("project_type%3Amod", url)
        self.assertIn("categories%3Afabric", url)
        self.assertIn("versions%3A1.20.1", url)

    def test_search_modpacks_uses_project_type(self):
        self.app.mods.search("modrinth", "", kind="modpack")
        url, _ = self.app.http.json_calls[-1]
        self.assertIn("project_type%3Amodpack", url)

    def test_pack_details_modrinth(self):
        class DetailsHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                assert "/project/sodium" in url, url
                return {
                    "id": "AANobbMI", "slug": "sodium", "title": "Sodium",
                    "description": "Fast renderer",
                    "body": "# Sodium\nFast renderer",
                    "icon_url": "https://cdn/i.png",
                    "downloads": 100, "followers": 5,
                    "categories": ["optimization"],
                    "game_versions": ["1.20.1"], "loaders": ["fabric"],
                    "license": {"name": "LGPL"},
                    "published": "2024-01-01T00:00:00Z",
                    "updated": "2026-01-01T00:00:00Z",
                    "gallery": [{"url": "https://cdn/g.png", "title": "shot"}],
                    "source_url": "https://github.com/x",
                    "issues_url": "",
                }

        self.app.http = DetailsHttp()
        pack = self.app.mods.pack_details("modrinth", "sodium")
        self.assertEqual(pack["name"], "Sodium")
        self.assertEqual(pack["game_versions"], ["1.20.1"])
        self.assertEqual(pack["gallery"][0]["url"], "https://cdn/g.png")
        self.assertEqual(pack["links"]["website"], "https://modrinth.com/modpack/sodium")
        self.assertEqual(pack["license"], "LGPL")

    def test_project_icon_modrinth(self):
        class IconHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                return {"icon_url": "https://cdn.modrinth.com/icon.png"}

        self.app.http = IconHttp()
        self.assertEqual(
            self.app.mods.project_icon("modrinth", "sodium"),
            "https://cdn.modrinth.com/icon.png",
        )

    def test_install_picks_compatible_version_and_dependencies(self):
        entry = self.app.mods.install(
            self.profile["id"], "modrinth", "sodium", kind="mod",
        )
        self.assertEqual(entry["version_id"], "v1")
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        self.assertTrue((mods_dir / "sodium.jar").is_file())
        self.assertTrue((mods_dir / "dep.jar").is_file())
        self.assertFalse((mods_dir / "sodium-old.jar").exists())
        profile = self.app.profiles.get(self.profile["id"])
        files = sorted(item["file"].split("/")[-1] for item in profile["mods"])
        self.assertEqual(files, ["dep.jar", "sodium.jar"])
        self.assertEqual(len(self.app.http.downloads), 2)

    def test_install_raises_without_compatible_version(self):
        with self.assertRaises(ModError):
            self.app.mods.install(
                self.profile["id"], "modrinth", "sodium", version_id="missing",
            )

    def test_installed_listing_and_remove(self):
        self.app.mods.install(self.profile["id"], "modrinth", "sodium")
        installed = self.app.mods.list_installed(self.profile["id"])
        self.assertEqual(len(installed), 2)
        target = next(item for item in installed if item["filename"] == "sodium.jar")
        self.app.mods.remove(self.profile["id"], target["file"])
        self.assertFalse((Path(self.tmp.name) / target["file"]).exists())
        remaining = self.app.mods.list_installed(self.profile["id"])
        self.assertEqual([item["filename"] for item in remaining], ["dep.jar"])

    def test_icons_are_fetched_in_bulk_and_cached(self):
        calls = []

        class IconsHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                calls.append(url)
                return [
                    {"id": "sodium", "icon_url": "https://cdn/sodium.png"},
                    {"id": "dep", "icon_url": ""},
                ]

        self.app.http = IconsHttp()
        profile = self.app.profiles.get(self.profile["id"])
        profile["mods"] = [
            {"file": "mods/sodium.jar", "provider": "modrinth", "project_id": "sodium"},
            {"file": "mods/dep.jar", "provider": "modrinth", "project_id": "dep"},
        ]
        self.app.profiles.save(profile)

        icons = self.app.mods.icons(self.profile["id"])
        self.assertEqual(icons, {"modrinth:sodium": "https://cdn/sodium.png"})
        self.assertEqual(len(calls), 1)
        self.assertIn("projects?ids=", calls[0])

        # Повторный вызов берёт значения из кэша и не ходит в сеть.
        self.assertEqual(self.app.mods.icons(self.profile["id"]), icons)
        self.assertEqual(len(calls), 1)

    def test_installed_mod_name_from_fabric_metadata(self):
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        jar = mods_dir / "appleskin-fabric-mc1.21.11-3.0.8.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("fabric.mod.json", json.dumps({
                "id": "appleskin", "name": "AppleSkin", "version": "3.0.8",
            }))
        profile = self.app.profiles.get(self.profile["id"])
        profile["mods"] = [{
            "file": "mods/" + jar.name, "name": jar.stem,
            "provider": "modrinth", "project_id": "appleskin",
        }]
        self.app.profiles.save(profile)

        item = self.app.mods.list_installed(self.profile["id"])[0]
        self.assertEqual(item["name"], "AppleSkin")

    def test_installed_mod_name_from_forge_metadata(self):
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        jar = mods_dir / "authme-fabric-9.1.0+1.21.11.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr(
                "META-INF/mods.toml",
                'modLoader="javafml"\n[[mods]]\nmodId="authme"\ndisplayName="AuthMe"\n',
            )
        self.app.profiles.save({
            **self.app.profiles.get(self.profile["id"]),
            "mods": [{"file": "mods/" + jar.name, "name": jar.stem}],
        })

        item = self.app.mods.list_installed(self.profile["id"])[0]
        self.assertEqual(item["name"], "AuthMe")

    def test_resource_pack_name_from_pack_mcmeta(self):
        packs = self.app.paths.profile_dir(self.profile["id"]) / "resourcepacks"
        packs.mkdir(exist_ok=True)
        archive_path = packs / "Donut Smp Essentials 1.0.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("pack.mcmeta", json.dumps({
                "pack": {"pack_format": 15, "description": "§6Donut SMP Essentials"},
            }))
        profile = self.app.profiles.get(self.profile["id"])
        profile["mods"] = [{
            "file": "resourcepacks/" + archive_path.name,
            "name": archive_path.stem, "provider": "curseforge", "project_id": "1",
        }]
        self.app.profiles.save(profile)

        item = self.app.mods.list_installed(self.profile["id"])[0]
        self.assertEqual(item["name"], "Donut SMP Essentials")

    def test_good_stored_name_wins_over_metadata(self):
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        jar = mods_dir / "sodium.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("fabric.mod.json", json.dumps({"name": "Sodium Internal"}))
        self.app.profiles.save({
            **self.app.profiles.get(self.profile["id"]),
            "mods": [{
                "file": "mods/sodium.jar", "name": "Sodium",
                "provider": "modrinth", "project_id": "sodium",
            }],
        })

        item = self.app.mods.list_installed(self.profile["id"])[0]
        self.assertEqual(item["name"], "Sodium")

    def test_check_updates_modrinth(self):
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        old = mods_dir / "sodium-old.jar"
        old.write_bytes(b"old")
        self.app.profiles.save({
            **self.app.profiles.get(self.profile["id"]),
            "mods": [{
                "file": "mods/" + old.name, "name": "Sodium",
                "provider": "modrinth", "project_id": "sodium",
                "version_id": "v-old", "kind": "mod", "sha1": "oldsha",
            }],
        })

        result = self.app.mods.check_updates(self.profile["id"])
        self.assertEqual(result["count"], 1)
        update = result["updates"][0]
        self.assertEqual(update["file"], "mods/" + old.name)
        self.assertEqual(update["version_id"], "v-new")
        self.assertEqual(update["filename"], "sodium-new.jar")

    def test_update_replaces_old_file(self):
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        old = mods_dir / "sodium-old.jar"
        old.write_bytes(b"old")
        self.app.profiles.save({
            **self.app.profiles.get(self.profile["id"]),
            "mods": [{
                "file": "mods/" + old.name, "name": "Sodium old",
                "provider": "modrinth", "project_id": "sodium",
                "version_id": "v-old", "kind": "mod", "sha1": "oldsha",
            }],
        })

        result = self.app.mods.update(self.profile["id"], "mods/" + old.name)
        self.assertTrue(result["file"].endswith("mods/sodium.jar"))
        self.assertFalse(old.exists())
        files = sorted(path.name for path in mods_dir.iterdir())
        self.assertEqual(files, ["dep.jar", "sodium.jar"])
        entries = self.app.profiles.get(self.profile["id"])["mods"]
        self.assertEqual(sorted(Path(entry["file"]).name for entry in entries), [
            "dep.jar", "sodium.jar",
        ])

    def test_remove_outside_profile_rejected(self):
        with self.assertRaises(Exception):
            self.app.mods.remove(self.profile["id"], "../../launcher_config.json")

    def test_search_modrinth_sort_and_category(self):
        self.app.mods.search(
            "modrinth", "", mc="1.20.1", loader="fabric",
            sort="relevance", category="optimization",
        )
        url, _ = self.app.http.json_calls[-1]
        self.assertIn("index=downloads", url)
        self.assertIn("categories%3Aoptimization", url)
        self.assertIn("categories%3Afabric", url)
        self.assertIn("project_type%3Amod", url)

        self.app.mods.search("modrinth", "sodium", sort="newest")
        url, _ = self.app.http.json_calls[-1]
        self.assertIn("index=newest", url)

        self.app.mods.search("modrinth", "sodium", sort="unknown")
        url, _ = self.app.http.json_calls[-1]
        self.assertIn("index=relevance", url)

    def test_modrinth_categories_are_cached_and_filtered(self):
        calls = []

        class TagsHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                calls.append(url)
                return [
                    {"name": "optimization", "project_type": "mod", "header": "performance"},
                    {"name": "adventure", "project_type": "modpack", "header": "adventure"},
                    {"name": "cursed", "project_type": "mod", "header": "fun"},
                ]

        self.app.http = TagsHttp()
        categories = self.app.mods.categories("mod")
        self.assertEqual([item["name"] for item in categories], ["cursed", "optimization"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.app.mods.categories("mod"), categories)
        self.assertEqual(len(calls), 1)

    def test_project_versions_maps_fields_and_filters(self):
        class VersionsHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                if "/projects?ids=" in url:
                    return [{"id": "dep", "title": "Fabric API"}]
                return [
                    {
                        "id": "v2", "name": "Sodium 2", "version_number": "2.0",
                        "version_type": "release",
                        "game_versions": ["1.20.1"], "loaders": ["fabric"],
                        "date_published": "2026-01-02T00:00:00Z", "downloads": 50,
                        "changelog": "## Changes\n- Faster",
                        "files": [{
                            "primary": True, "filename": "sodium-2.jar", "size": 123,
                            "url": "https://cdn.modrinth.com/sodium-2.jar",
                            "hashes": {"sha1": "abc"},
                        }],
                        "dependencies": [
                            {"project_id": "dep", "version_id": "d1", "dependency_type": "required"},
                        ],
                    },
                    {
                        "id": "v1", "name": "Sodium 1", "version_number": "1.0",
                        "version_type": "beta",
                        "game_versions": ["1.19.2"], "loaders": ["forge"],
                        "files": [], "dependencies": [],
                    },
                ]

        self.app.http = VersionsHttp()
        result = self.app.mods.project_versions(
            "modrinth", "sodium", kind="mod", mc="1.20.1", loader="fabric", compatible=True,
        )
        self.assertTrue(result["supported"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["compatible_total"], 1)
        version = result["versions"][0]
        self.assertEqual(version["id"], "v2")
        self.assertEqual(version["filename"], "sodium-2.jar")
        self.assertEqual(version["file_size"], 123)
        self.assertEqual(version["changelog"], "## Changes\n- Faster")
        self.assertTrue(version["compatible"])
        self.assertEqual(version["dependencies"][0]["project_id"], "dep")
        self.assertEqual(result["dependency_titles"], {"dep": "Fabric API"})

        everything = self.app.mods.project_versions(
            "modrinth", "sodium", kind="mod", mc="1.20.1", loader="fabric", compatible=False,
        )
        self.assertEqual(everything["total"], 2)
        self.assertFalse(everything["versions"][1]["compatible"])

    def test_install_uses_explicit_version_id(self):
        entry = self.app.mods.install(
            self.profile["id"], "modrinth", "sodium", version_id="v-old", kind="mod",
        )
        self.assertEqual(entry["version_id"], "v-old")
        self.assertTrue(any(url.endswith("/old.jar") for url in self.app.http.downloads))


class CurseForgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.app.http = FakeHttp()
        self.profile = self.app.profiles.create({
            "name": "Forge pack", "mc_version": "1.20.1",
            "loader": "forge", "loader_version": "47.2.0",
        })

    def test_search_requires_api_key(self):
        self.app.config.set("curseforge_api_key", "")
        with self.assertRaises(ModError):
            self.app.mods.search("curseforge", "jei", mc="1.20.1", loader="forge")

    def test_search_with_api_key(self):
        self.app.config.set("curseforge_api_key", "key")
        result = self.app.mods.search("curseforge", "jei", mc="1.20.1", loader="forge")
        self.assertEqual(result["total"], 1)
        hit = result["hits"][0]
        self.assertEqual(hit["id"], 123)
        self.assertEqual(hit["name"], "JEI")
        _, headers = self.app.http.json_calls[0]
        self.assertEqual(headers["x-api-key"], "key")

    def test_search_modpacks_uses_class_4471(self):
        self.app.config.set("curseforge_api_key", "key")
        result = self.app.mods.search("curseforge", "", kind="modpack")
        url, _ = self.app.http.json_calls[-1]
        self.assertIn("classId=4471", url)
        self.assertIn("provider", result["hits"][0])

    def test_pack_details_curseforge(self):
        self.app.config.set("curseforge_api_key", "key")

        class CFHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                if url.endswith("/description"):
                    return {"data": "<p>Hello <b>world</b></p>"}
                return {"data": {
                    "id": 1, "name": "Pack", "summary": "s", "downloadCount": 10,
                    "logo": {"thumbnailUrl": "https://cdn/l.png"},
                    "categories": [{"name": "Adventure"}],
                    "latestFilesIndexes": [{"gameVersion": "1.20.1", "modLoader": 1}],
                    "links": {"websiteUrl": "https://cf/pack"},
                    "screenshots": [{"thumbnailUrl": "https://cdn/s.png"}],
                }}

        self.app.http = CFHttp()
        pack = self.app.mods.pack_details("curseforge", "1")
        self.assertEqual(pack["name"], "Pack")
        self.assertIn("Hello", pack["description"])
        self.assertIn("<b>world</b>", pack["description"])
        self.assertEqual(pack["game_versions"], ["1.20.1"])
        self.assertEqual(pack["loaders"], ["forge"])
        self.assertEqual(pack["links"]["website"], "https://cf/pack")
        self.assertEqual(pack["gallery"][0]["url"], "https://cdn/s.png")

    def test_curseforge_cdn_fallback_url(self):
        self.assertEqual(
            curseforge_file_url(3639017, "moreoverlays-1.18.18-mc1.16.5.jar"),
            "https://mediafilez.forgecdn.net/files/3639/17/"
            "moreoverlays-1.18.18-mc1.16.5.jar",
        )

    def test_install_falls_back_to_curseforge_cdn(self):
        self.app.config.set("curseforge_api_key", "key")

        class BlockedHttp:
            def __init__(self):
                self.url = ""

            def get_json(self, url, headers=None, timeout=None):
                return {"data": [{
                    "id": 3639017, "displayName": "MoreOverlays",
                    "fileName": "moreoverlays-1.18.18-mc1.16.5.jar",
                    "downloadUrl": None, "fileLength": 3,
                    "hashes": [], "dependencies": [],
                }]}

            def download(self, url, dest, **kwargs):
                self.url = url
                dest = Path(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"JAR")
                return dest

        http = BlockedHttp()
        self.app.http = http
        entry = self.app.mods.install(self.profile["id"], "curseforge", "391382")
        self.assertIn("mediafilez.forgecdn.net/files/3639/17/", http.url)
        self.assertTrue(entry["file"].endswith(
            "moreoverlays-1.18.18-mc1.16.5.jar"
        ))

    def test_check_updates_curseforge_with_numeric_loader(self):
        self.app.config.set("curseforge_api_key", "key")
        mods_dir = self.app.paths.profile_dir(self.profile["id"]) / "mods"
        jar = mods_dir / "jei.jar"
        jar.write_bytes(b"old")
        self.app.profiles.save({
            **self.app.profiles.get(self.profile["id"]),
            "mods": [{
                "file": "mods/" + jar.name, "name": "JEI",
                "provider": "curseforge", "project_id": "123",
                "version_id": "7", "kind": "mod", "sha1": "oldsha",
            }],
        })

        class CFUpdatesHttp:
            @staticmethod
            def post_json(url, payload, headers=None, timeout=None):
                return {"data": [{
                    "id": 123,
                    "latestFilesIndexes": [{
                        "gameVersion": "1.20.1", "modLoader": 1,
                        "fileId": 99, "filename": "jei-new.jar",
                    }],
                }]}

        self.app.http = CFUpdatesHttp()
        result = self.app.mods.check_updates(self.profile["id"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["updates"][0]["version_id"], "99")

    def test_project_icon_curseforge(self):
        self.app.config.set("curseforge_api_key", "key")

        class IconHttp:
            @staticmethod
            def get_json(url, headers=None, timeout=None):
                return {"data": {"logo": {"thumbnailUrl": "https://cdn/logo.png"}}}

        self.app.http = IconHttp()
        self.assertEqual(
            self.app.mods.project_icon("curseforge", "1"),
            "https://cdn/logo.png",
        )

    def test_install_writes_file(self):
        self.app.config.set("curseforge_api_key", "key")
        entry = self.app.mods.install(
            self.profile["id"], "curseforge", "123", kind="mod",
        )
        self.assertEqual(entry["provider"], "curseforge")
        self.assertTrue(
            (self.app.paths.profile_dir(self.profile["id"]) / "mods" / "jei.jar").is_file()
        )


if __name__ == "__main__":
    unittest.main()
