import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from launcher.app import App
from launcher.loaders import FML_LIBS, LoaderService, neoforge_mc, version_kind
from launcher.net import HttpStatusError


class LoaderMappingTest(unittest.TestCase):
    def test_neoforge_mc_mapping(self):
        self.assertEqual(neoforge_mc("21.1.72"), "1.21.1")
        self.assertEqual(neoforge_mc("21.0.5"), "1.21")
        self.assertEqual(neoforge_mc("20.2.88"), "1.20.2")
        self.assertEqual(neoforge_mc("20.6.119"), "1.20.6")
        self.assertEqual(neoforge_mc("invalid"), "")

    def test_version_kind(self):
        self.assertEqual(version_kind("1.20.1"), "vanilla")
        self.assertEqual(version_kind("fabric-loader-0.15.0-1.20.1"), "fabric")
        self.assertEqual(version_kind("1.20.1-forge-47.2.0"), "forge")
        self.assertEqual(version_kind("neoforge-21.1.72"), "neoforge")

    def test_version_sorting(self):
        key = LoaderService._version_key
        self.assertGreater(key("47.2.0"), key("47.1.10"))
        self.assertGreater(key("21.1.72"), key("21.1.7"))


class LoaderServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)

    def test_forge_versions_filter_and_sort(self):
        self.app.loaders._maven_versions = lambda url: [
            "1.20.1-47.1.3",
            "1.20.1-47.2.0",
            "1.20.2-48.0.1",
            "1.20.1-47.2.0_mapped_official_1.20.1",
        ]
        versions = self.app.loaders.forge_versions("1.20.1")
        self.assertEqual([v["version"] for v in versions], ["47.2.0", "47.1.3"])

    def test_fabric_versions_mapping(self):
        self.app.http.get_json = lambda url, headers=None, timeout=None: [
            {"loader": {"version": "0.16.5", "stable": True}},
            {"loader": {"version": "0.17.0-beta", "stable": False}},
        ]
        versions = self.app.loaders.fabric_versions("1.20.1")
        self.assertEqual(versions[0]["version"], "0.16.5")
        self.assertTrue(versions[0]["stable"])

    def test_neoforge_versions_filtered_by_mc(self):
        self.app.loaders._maven_versions = lambda url: [
            "21.1.72", "21.1.70", "21.4.1", "20.4.237",
        ]
        versions = self.app.loaders.neoforge_versions("1.21.1")
        self.assertEqual([v["version"] for v in versions], ["21.1.72", "21.1.70"])

    def test_unknown_loader_raises(self):
        with self.assertRaises(ValueError):
            self.app.loaders.available("bukkit", "1.20.1")

    def test_installer_mirror_argument(self):
        jar = self.app.paths.temp / "installer.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("version.json", "{}")
            archive.writestr("install_profile.json", json.dumps({"mirrorList": "https://x"}))
        self.assertTrue(self.app.loaders._installer_supports_mirror(jar))
        # По умолчанию (official) установщик не переводится на зеркало.
        self.assertNotIn("--mirror", self.app.loaders._installer_args(jar, Path("java")))

        self.app.config.patch_section("network", {"download_source": "auto"})
        args = self.app.loaders._installer_args(jar, Path("java"))
        self.assertIn("--mirror", args)
        self.assertEqual(args[-1], "https://bmclapi.bangbang93.com/maven/")

        # Прокси-зеркало (Millida) не отдаёт Maven-раскладку, но BMCLAPI — да.
        self.app.config.patch_section("network", {"mirror": "https://api.millida.net/v2"})
        args = self.app.loaders._installer_args(jar, Path("java"))
        self.assertIn("--mirror", args)
        self.assertEqual(args[-1], "https://bmclapi.bangbang93.com/maven/")

        self.app.config.patch_section("network", {"download_source": "official"})
        self.assertNotIn("--mirror", self.app.loaders._installer_args(jar, Path("java")))

        legacy = self.app.paths.temp / "legacy-installer.jar"
        with zipfile.ZipFile(legacy, "w") as archive:
            archive.writestr("version.json", "{}")
            archive.writestr("install_profile.json", "{}")
        self.assertFalse(self.app.loaders._installer_supports_mirror(legacy))
        self.assertNotIn("--mirror", self.app.loaders._installer_args(legacy, Path("java")))

    def test_installer_libraries_are_collected_for_preload(self):
        jar = self.app.paths.temp / "neo-installer.jar"
        artifact = {
            "path": "net/neoforged/a/1/a-1.jar",
            "url": "https://maven.neoforged.net/releases/net/neoforged/a/1/a-1.jar",
            "sha1": "a" * 40,
            "size": 10,
        }
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("install_profile.json", json.dumps({
                "libraries": [
                    {"downloads": {"artifact": artifact}},
                    {"downloads": {"artifact": dict(artifact, path="./" + artifact["path"])}},
                    {"name": "net.example:no-download:1.0"},
                    {"downloads": {"artifact": {
                        "path": "../../evil.jar",
                        "url": "https://example.com/evil.jar",
                    }}},
                ],
            }))
            archive.writestr("version.json", json.dumps({
                "libraries": [{"downloads": {"artifact": {
                    "path": "org/example/b/2/b-2.jar",
                    "url": "https://libraries.minecraft.net/org/example/b/2/b-2.jar",
                }}}],
            }))
        items = self.app.loaders._installer_libraries(jar)
        self.assertEqual(len(items), 2)
        destinations = {Path(item["dest"]) for item in items}
        self.assertIn(self.app.paths.libraries / "net/neoforged/a/1/a-1.jar", destinations)
        self.assertIn(self.app.paths.libraries / "org/example/b/2/b-2.jar", destinations)
        self.assertTrue(all(self.app.paths.is_inside(dest) for dest in destinations))

    def test_vanilla_jar_is_seeded_for_installer(self):
        directory = self.app.paths.version_dir("1.20.1")
        directory.mkdir(parents=True)
        (directory / "client.jar").write_bytes(b"client" * 10)
        self.app.loaders._seed_vanilla_jar("1.20.1")
        seeded = directory / "1.20.1.jar"
        self.assertEqual(seeded.read_bytes(), b"client" * 10)

        (directory / "client.jar").write_bytes(b"updated!" * 20)
        self.app.loaders._seed_vanilla_jar("1.20.1")
        self.assertEqual(seeded.read_bytes(), b"updated!" * 20)


class FakeTask:
    def __init__(self):
        self.stages = []
        self.percent = 0

    def progress(self, percent, stage=None, detail=""):
        self.percent = percent
        if stage:
            self.stages.append(stage)

    def check_cancelled(self):
        return None

    def log(self, message):
        return None


class ProfileServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)

    def test_create_required_fields(self):
        with self.assertRaises(ValueError):
            self.app.profiles.create({"name": "No version"})
        profile = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        self.assertEqual(profile["loader"], "vanilla")
        directory = self.app.paths.profile_dir(profile["id"])
        for sub in ("mods", "config", "saves", "resourcepacks", "shaderpacks", "logs"):
            self.assertTrue((directory / sub).is_dir(), sub)

    def test_create_requires_loader_version(self):
        with self.assertRaises(ValueError):
            self.app.profiles.create({
                "name": "Fabric", "mc_version": "1.20.1", "loader": "fabric",
            })

    def test_update_resets_installed_version(self):
        profile = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        profile["version_id"] = "1.20.1"
        self.app.profiles.save(profile)
        updated = self.app.profiles.update(profile["id"], {"mc_version": "1.20.2"})
        self.assertEqual(updated["version_id"], "")
        self.assertEqual(updated["mc_version"], "1.20.2")

    def test_installed_detection(self):
        profile = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        self.assertFalse(self.app.profiles.is_installed(profile))
        directory = self.app.paths.versions / "1.20.1"
        directory.mkdir(parents=True)
        (directory / "1.20.1.json").write_text('{"id": "1.20.1"}', "utf-8")
        profile["version_id"] = "1.20.1"
        self.assertTrue(self.app.profiles.is_installed(profile))

    def test_install_downloads_java_and_marks_ready(self):
        profile = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        directory = self.app.paths.versions / "1.20.1"
        directory.mkdir(parents=True)
        (directory / "1.20.1.json").write_text('{"id": "1.20.1"}', "utf-8")
        (directory / "client.jar").write_bytes(b"client")

        self.app.loaders.install = lambda mc, loader, version, task: {"version_id": "1.20.1"}
        self.app.minecraft.ensure_version = lambda version_id, task: {"java_major": 17}
        called = []
        self.app.java.ensure_java = lambda major, task=None: called.append(major) or None

        task = FakeTask()
        result = self.app.profiles.install(profile["id"], task)
        self.assertEqual(called, [17])
        self.assertEqual(result["profile"]["version_id"], "1.20.1")
        self.assertFalse(self.app.profiles.is_ready(profile), "Java ещё не установлена")

        self.app.java.ensure_java = lambda major, task=None: (
            self.app.paths.runtimes / "java-17" / "bin" / "java.exe"
        )
        binary = self.app.paths.runtimes / "java-17" / "bin" / "java.exe"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"java")
        saved = self.app.profiles.get(profile["id"])
        self.assertTrue(self.app.profiles.is_ready(saved))
        self.assertIn("java.detect", task.stages)

    def test_clone_and_delete(self):
        profile = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        mods = self.app.paths.profile_dir(profile["id"]) / "mods"
        (mods / "a.jar").write_bytes(b"jar")
        clone = self.app.profiles.clone(profile["id"], "Copy")
        self.assertNotEqual(clone["id"], profile["id"])
        self.assertTrue((self.app.paths.profile_dir(clone["id"]) / "mods" / "a.jar").is_file())
        self.app.profiles.delete(clone["id"])
        self.assertFalse(self.app.paths.profile_dir(clone["id"]).exists())

    def test_delete_unknown_profile(self):
        with self.assertRaises(KeyError):
            self.app.profiles.delete("p-unknown")

    def test_list_contains_status(self):
        self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        items = self.app.profiles.list()
        self.assertEqual(len(items), 1)
        self.assertIn("installed", items[0])
        self.assertFalse(items[0]["installed"])

    def test_profile_folder_uses_name(self):
        profile = self.app.profiles.create({"name": "My Pack", "mc_version": "1.20.1"})
        directory = self.app.paths.profiles / "My Pack"
        self.assertEqual(profile["dir"], "My Pack")
        self.assertTrue(directory.is_dir())
        self.assertTrue((directory / "launcher-profile.json").is_file())
        self.assertEqual(self.app.paths.profile_dir(profile["id"]), directory)
        self.assertEqual(self.app.profiles.directory(profile["id"]), directory)

    def test_duplicate_names_get_unique_folder(self):
        first = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        second = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        self.assertEqual(first["dir"], "Pack")
        self.assertEqual(second["dir"], "Pack (2)")
        self.assertNotEqual(self.app.paths.profile_dir(first["id"]),
                            self.app.paths.profile_dir(second["id"]))

    def test_rename_moves_folder(self):
        profile = self.app.profiles.create({"name": "Old name", "mc_version": "1.20.1"})
        self.app.profiles.update(profile["id"], {"name": "New name"})
        self.assertFalse((self.app.paths.profiles / "Old name").exists())
        moved = self.app.paths.profiles / "New name"
        self.assertTrue((moved / "launcher-profile.json").is_file())
        self.assertEqual(self.app.paths.profile_dir(profile["id"]), moved)

    def test_unsafe_name_is_sanitized(self):
        profile = self.app.profiles.create({
            "name": 'Bad/Name:*?"<>|', "mc_version": "1.20.1",
        })
        folder = profile["dir"]
        for char in '/\\:*?"<>|':
            self.assertNotIn(char, folder)
        self.assertTrue((self.app.paths.profiles / folder / "launcher-profile.json").is_file())

    def test_legacy_id_folder_is_migrated(self):
        profile = self.app.profiles.create({"name": "Pack", "mc_version": "1.20.1"})
        source = self.app.paths.profiles / "Pack"
        legacy = self.app.paths.profiles / profile["id"]
        source.rename(legacy)
        meta = json.loads((legacy / "launcher-profile.json").read_text("utf-8"))
        meta.pop("dir", None)
        (legacy / "launcher-profile.json").write_text(json.dumps(meta), "utf-8")
        self.app.profiles._reindex()
        self.assertTrue((self.app.paths.profiles / "Pack" / "launcher-profile.json").is_file())
        self.assertFalse(legacy.exists())
        self.assertEqual(self.app.paths.profile_dir(profile["id"]),
                         self.app.paths.profiles / "Pack")


class LegacyForgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.app.minecraft.ensure_version = lambda version_id, task=None: {}
        self.downloads = []

    def _prepare_vanilla(self, mc="1.4.7"):
        directory = self.app.paths.version_dir(mc)
        directory.mkdir(parents=True, exist_ok=True)
        meta = {
            "id": mc,
            "type": "release",
            "mainClass": "net.minecraft.launchwrapper.Launch",
            "minecraftArguments": "--username ${auth_player_name} --gameDir ${game_directory}",
            "downloads": {
                "client": {"url": "https://piston.example/client.jar", "sha1": "a" * 40}
            },
            "libraries": [],
        }
        (directory / f"{mc}.json").write_text(json.dumps(meta), "utf-8")
        _write_zip(directory / "client.jar", {"net/minecraft/client/Minecraft.class": b"vanilla"})
        return directory

    def _fake_download(self, archives):
        def download(url, dest, **kwargs):
            self.downloads.append(url)
            dest = Path(dest)
            if "installer.jar" in url:
                raise HttpStatusError(404, url)
            for suffix, files in archives.items():
                if url.endswith(suffix):
                    _write_zip(dest, files)
                    return dest
            fml_names = {name for name, _, _ in FML_LIBS}
            if dest.name in fml_names:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"lib:" + dest.name.encode())
                return dest
            raise HttpStatusError(404, url)

        return download

    def test_merge_client_jar_keeps_forge_meta_inf(self):
        base = Path(self.tmp.name) / "base.jar"
        overlay_path = Path(self.tmp.name) / "overlay.zip"
        target = Path(self.tmp.name) / "out.jar"
        _write_zip(base, {
            "a.class": b"vanilla",
            "b.class": b"only-vanilla",
            "META-INF/MANIFEST.MF": b"mojang",
        })
        _write_zip(overlay_path, {
            "a.class": b"forge",
            "cpw/mods/fml/relauncher/FMLRelauncher.class": b"relauncher",
            "META-INF/MANIFEST.MF": b"forge-manifest",
        })
        with zipfile.ZipFile(overlay_path) as overlay:
            LoaderService._merge_client_jar(base, overlay, target)
        with zipfile.ZipFile(target) as merged:
            self.assertEqual(merged.read("a.class"), b"forge")
            self.assertEqual(merged.read("b.class"), b"only-vanilla")
            self.assertEqual(merged.read("META-INF/MANIFEST.MF"), b"forge-manifest")
            self.assertNotIn("META-INF/MOJANG.SF", merged.namelist())

    def test_install_forge_falls_back_to_legacy_archive(self):
        self._prepare_vanilla()
        self.app.loaders.forge_versions = lambda mc: [
            {"version": "6.6.2.534", "maven": "1.4.7-6.6.2.534"}
        ]
        self.app.http.download = self._fake_download({
            "-universal.zip": {
                "net/minecraft/client/Minecraft.class": b"forge",
                "cpw/mods/fml/relauncher/FMLRelauncher.class": b"relauncher",
            },
        })
        version_id = self.app.loaders.install_forge("1.4.7", "6.6.2.534", FakeTask())
        self.assertEqual(version_id, "1.4.7-forge-6.6.2.534")
        directory = self.app.paths.version_dir(version_id)
        meta = json.loads((directory / f"{version_id}.json").read_text("utf-8"))
        self.assertEqual(meta["inheritsFrom"], "1.4.7")
        self.assertEqual(meta["mllLaunchJar"], "client.jar")
        self.assertTrue(meta["mllLegacyForge"])
        self.assertEqual(meta["downloads"], {"client": {}})
        self.assertEqual(len(meta["mllFmlLibs"]), len(FML_LIBS))
        self.assertIn("--gameDir", meta["minecraftArguments"])
        with zipfile.ZipFile(directory / "client.jar") as jar:
            self.assertEqual(jar.read("net/minecraft/client/Minecraft.class"), b"forge")
            self.assertIn("cpw/mods/fml/relauncher/FMLRelauncher.class", jar.namelist())
        for name, _, _ in FML_LIBS:
            self.assertTrue((directory / "fml-libs" / name).is_file(), name)

    def test_install_forge_uses_old_installer_profile(self):
        parent_dir = self._prepare_vanilla("1.5.2")
        parent_meta = json.loads((parent_dir / "1.5.2.json").read_text("utf-8"))
        parent_meta["libraries"] = [{"name": "org.lwjgl.lwjgl:lwjgl:2.9.0"}]
        (parent_dir / "1.5.2.json").write_text(json.dumps(parent_meta), "utf-8")
        installer = Path(self.tmp.name) / "old-installer.jar"
        _write_zip(installer, {
            "install_profile.json": json.dumps({
                "install": {"filePath": "minecraftforge-universal-1.5.2-7.8.1.738.jar"},
                "versionInfo": {
                    "mainClass": "net.minecraft.launchwrapper.Launch",
                    "minecraftArguments": (
                        "--gameDir ${game_directory} "
                        "--tweakClass net.minecraftforge.legacy._1_5_2.LibraryFixerTweaker"
                    ),
                    "libraries": [
                        {
                            "name": "net.minecraftforge:minecraftforge:7.8.1.738",
                            "url": "https://maven.minecraftforge.net/",
                        },
                        {
                            "name": "org.example:extra:1.0",
                            "url": "https://maven.minecraftforge.net/",
                        },
                        {"name": "net.minecraft:launchwrapper:1.5"},
                        {"name": "org.lwjgl.lwjgl:lwjgl:2.9.0"},
                    ],
                },
            }).encode("utf-8"),
            "minecraftforge-universal-1.5.2-7.8.1.738.jar": _zip_bytes({
                "net/minecraft/client/Minecraft.class": b"forge152",
            }),
        })
        self.app.loaders.forge_versions = lambda mc: [
            {"version": "7.8.1.738", "maven": "1.5.2-7.8.1.738"}
        ]

        def download(url, dest, **kwargs):
            self.downloads.append(url)
            dest = Path(dest)
            if "installer.jar" in url:
                dest.write_bytes(installer.read_bytes())
                return dest
            fml_names = {name for name, _, _ in FML_LIBS}
            if dest.name in fml_names:
                dest.write_bytes(b"lib")
                return dest
            raise HttpStatusError(404, url)

        self.app.http.download = download
        version_id = self.app.loaders.install_forge("1.5.2", "7.8.1.738", FakeTask())
        self.assertEqual(version_id, "1.5.2-forge-7.8.1.738")
        directory = self.app.paths.version_dir(version_id)
        meta = json.loads((directory / f"{version_id}.json").read_text("utf-8"))
        self.assertEqual(meta["mainClass"], "net.minecraft.launchwrapper.Launch")
        self.assertIn("LibraryFixerTweaker", meta["minecraftArguments"])
        names = [lib["name"] for lib in meta["libraries"]]
        self.assertIn("org.example:extra:1.0", names)
        self.assertIn("net.minecraft:launchwrapper:1.5", names)
        self.assertNotIn("net.minecraftforge:minecraftforge:7.8.1.738", names)
        self.assertNotIn("org.lwjgl.lwjgl:lwjgl:2.9.0", names, "ванильная библиотека")
        self.assertNotIn("mllFmlLibs", meta)
        with zipfile.ZipFile(directory / "client.jar") as jar:
            self.assertEqual(jar.read("net/minecraft/client/Minecraft.class"), b"forge152")
        self.assertFalse((self.app.paths.temp / "minecraftforge-universal-1.5.2-7.8.1.738.jar").exists())

    def test_installer_is_modern_detection(self):
        modern = Path(self.tmp.name) / "modern.jar"
        old = Path(self.tmp.name) / "old.jar"
        _write_zip(modern, {"version.json": b"{}", "install_profile.json": b"{}"})
        _write_zip(old, {"install_profile.json": b"{}"})
        self.assertTrue(LoaderService._installer_is_modern(modern))
        self.assertFalse(LoaderService._installer_is_modern(old))

    def test_legacy_client_zip_without_relauncher(self):
        self._prepare_vanilla("1.2.5")
        self.app.http.download = self._fake_download({
            "-client.zip": {"net/minecraft/client/Minecraft.class": b"forge125"},
        })
        version_id = self.app.loaders.install_forge_legacy(
            "1.2.5", "1.2.5-3.4.9.171", "3.4.9.171", FakeTask()
        )
        directory = self.app.paths.version_dir(version_id)
        meta = json.loads((directory / f"{version_id}.json").read_text("utf-8"))
        self.assertNotIn("mllFmlLibs", meta)
        self.assertFalse((directory / "fml-libs").exists())
        self.assertTrue(any(url.endswith("-client.zip") for url in self.downloads))
        self.assertTrue(any(url.endswith("-universal.zip") for url in self.downloads))

    def test_resolve_uses_version_local_launch_jar(self):
        self._prepare_vanilla()
        version_id = "1.4.7-forge-6.6.2.534"
        directory = self.app.paths.version_dir(version_id)
        directory.mkdir(parents=True)
        (directory / "client.jar").write_bytes(b"patched")
        meta = {
            "id": version_id,
            "inheritsFrom": "1.4.7",
            "mainClass": "net.minecraft.launchwrapper.Launch",
            "downloads": {"client": {}},
            "libraries": [],
            "minecraftArguments": "--gameDir ${game_directory}",
            "mllLaunchJar": "client.jar",
            "mllLegacyForge": True,
            "mllFmlLibs": ["argo-2.25.jar"],
        }
        (directory / f"{version_id}.json").write_text(json.dumps(meta), "utf-8")
        resolved = self.app.minecraft.resolve(version_id)
        self.assertEqual(resolved.launch_jar, directory / "client.jar")
        self.assertTrue(resolved.legacy_forge)
        self.assertEqual(resolved.fml_libs, ["argo-2.25.jar"])
        self.assertEqual(resolved.main_class, "net.minecraft.launchwrapper.Launch")
        self.assertIsNone(resolved.client_jar)

    def test_prepare_legacy_libs_copies_into_game_dir(self):
        version_id = "1.4.7-forge-6.6.2.534"
        directory = self.app.paths.version_dir(version_id)
        (directory / "fml-libs").mkdir(parents=True)
        (directory / "fml-libs" / "argo-2.25.jar").write_bytes(b"lib")
        meta = {"id": version_id, "mainClass": "x", "mllFmlLibs": ["argo-2.25.jar"]}
        (directory / f"{version_id}.json").write_text(json.dumps(meta), "utf-8")
        game_dir = Path(self.tmp.name) / "game"
        self.app.loaders.prepare_legacy_libs(version_id, game_dir)
        self.assertEqual((game_dir / "lib" / "argo-2.25.jar").read_bytes(), b"lib")
        self.app.loaders.prepare_legacy_libs(version_id, game_dir)
        self.assertEqual(
            sorted(path.name for path in (game_dir / "lib").iterdir()),
            ["argo-2.25.jar"],
        )


def _write_zip(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def _zip_bytes(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


if __name__ == "__main__":
    unittest.main()
